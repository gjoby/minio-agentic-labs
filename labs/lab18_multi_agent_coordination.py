"""Lab 18 -- Multi-agent coordination with conditional writes, no database.

Use case: several agent workers share one queue of cases and one findings
table. Two things must never happen: two workers taking the same case, and
one worker's write silently erasing another's (a lost update).

Lab 04's "one writer" check is check-then-write: it reads the snapshot,
compares, then writes. Two writers that check at the same moment both
pass. This lab makes that race happen on purpose, then fixes it with the
server's own compare-and-swap: conditional PUTs (If-None-Match: * to
create only if absent, If-Match: <ETag> to replace only if unchanged).
MinIO evaluates the condition atomically, so exactly one writer wins.

Honest scope: the race in part A is forced with a barrier so it happens
on every run; in production it happens rarely, which is worse.
"""
import json, os, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import BUCKET, Proof, ensure_bucket, error_code, get_text, put_text, standalone
from labs.lab04_tables import current_snapshot, read_findings, row, table_key, write_findings

META = {
    "id": "18", "slug": "lab18", "title": "Multi-agent coordination: conditional writes",
    "file": "labs/lab18_multi_agent_coordination.py",
    "video": "Use-case lab (Tables course: one writer)", "deck": "Deck Module 4 (Tables)",
    "aistor": "AIStor and MinIO conditional writes (If-Match, If-None-Match on PUT); AIStor Tables uses "
              "the same atomic commit idea for Iceberg. Here: plain S3 conditional PUTs.",
    "concept": "Agents coordinate through storage. A create-only claim gives each case to exactly one "
               "worker, and compare-and-swap on the ETag stops lost updates without a lock server or a "
               "database.",
    "steps": [
        "Force two writers through Lab 04's check-then-write at the same moment: one update is lost.",
        "Do the same with If-Match on the ETag: exactly one wins, the loser gets 412 and retries.",
        "Run 8 workers adding findings concurrently with retry: all 8 rows survive.",
        "Five workers race to claim CASE-1042 with If-None-Match: exactly one gets it.",
        "An expired lease is taken over with If-Match by exactly one of two contenders.",
    ],
    "scope": "Leases use the server clock only through ETags; expiry times are written by the workers, so "
             "real deployments should allow for clock skew. The forced race uses a barrier.",
    "say": "I found a race in my own one-writer check and replaced it with the server's compare-and-swap: "
           "with If-Match on the ETag, eight concurrent agents lose zero updates.",
    "break_it": [
        "Remove IfMatch from cas_put: the eight-worker check loses rows.",
        "Remove IfNoneMatch from claim: more than one worker claims the case.",
    ],
    "customer": "You can run many agents on one queue without adding a coordination database: the object "
                "store itself guarantees one owner per case and no lost writes.",
}

TABLE = "lab18/tables/findings.jsonl"


class RaceClient:
    """Makes two writers pass Lab 04's freshness check together: both threads
    wait at a barrier right after they read the table's current version."""

    def __init__(self, s3, barrier, key):
        self._s3, self._barrier, self._key = s3, barrier, key

    def __getattr__(self, name):
        attr = getattr(self._s3, name)
        if name != "head_object":
            return attr

        def head_then_wait(*a, **kw):
            r = attr(*a, **kw)
            if kw.get("Key") == self._key and threading.current_thread().name.startswith("racer"):
                self._barrier.wait(timeout=10)
            return r
        return head_then_wait


def read_table(s3, bucket):
    """Returns (rows, etag); empty table if absent."""
    try:
        obj = s3.get_object(Bucket=bucket, Key=TABLE)
    except s3.exceptions.ClientError as e:
        if error_code(e) in ("NoSuchKey", "404"):
            return [], None
        raise
    text = obj["Body"].read().decode()
    return [json.loads(l) for l in text.splitlines() if l], obj["ETag"]


def cas_put(s3, bucket, rows, etag):
    """Replace the table only if nobody changed it since we read it."""
    body = "\n".join(json.dumps(r, sort_keys=True) for r in rows).encode()
    kw = {"IfMatch": etag} if etag else {"IfNoneMatch": "*"}
    try:
        s3.put_object(Bucket=bucket, Key=TABLE, Body=body, **kw)
        return True
    except s3.exceptions.ClientError as e:
        if error_code(e) in ("PreconditionFailed", "412", "ConditionalRequestConflict"):
            return False
        raise


def add_finding(s3, bucket, finding, stats):
    """Read, modify, compare-and-swap; retry on conflict."""
    for attempt in range(50):
        rows, etag = read_table(s3, bucket)
        if cas_put(s3, bucket, rows + [finding], etag):
            stats["retries"] += attempt
            return True
        time.sleep(0.01 * (attempt + 1))
    return False


def claim(s3, bucket, key, worker, ttl=60, etag=None):
    body = json.dumps({"owner": worker, "expires": time.time() + ttl}).encode()
    kw = {"IfMatch": etag} if etag else {"IfNoneMatch": "*"}
    try:
        s3.put_object(Bucket=bucket, Key=key, Body=body, **kw)
        return True
    except s3.exceptions.ClientError as e:
        if error_code(e) in ("PreconditionFailed", "412", "ConditionalRequestConflict"):
            return False
        raise


def run_threads(n, target, prefix="worker"):
    out = [None] * n
    ts = [threading.Thread(target=lambda i=i: out.__setitem__(i, target(i)), name=f"{prefix}-{i}")
          for i in range(n)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    return out


def run(s3, bucket=BUCKET):
    p = Proof("Lab 18 multi-agent coordination")
    ensure_bucket(s3, bucket)

    p.step("A: Lab 04's check-then-write under a real race")
    ns = "investigator"
    base = write_findings(s3, ns, "investigator-agent", [row("CASE-1041", "open", "run-000")],
                          based_on=current_snapshot(s3, ns, bucket=bucket), bucket=bucket)
    snap = base["version"]
    racer = RaceClient(s3, threading.Barrier(2), table_key(ns))
    results = run_threads(2, lambda i: write_findings(
        racer, ns, "investigator-agent", [row(f"CASE-20{i}0", "open", f"race-{i}")],
        based_on=snap, bucket=bucket), prefix="racer")
    cases = {r["case"] for r in read_findings(s3, ns, bucket=bucket)}
    both_ok = all(r and r["ok"] for r in results)
    lost = {"CASE-2000", "CASE-2010"} - cases
    p.check("check-then-write: both racers are told OK, yet one update is lost",
            both_ok and len(lost) == 1, f"both ok={both_ok}; lost {sorted(lost)}")

    p.step("B: compare-and-swap on the ETag")
    rows, etag = read_table(s3, bucket)
    first = cas_put(s3, bucket, rows + [{"case": "CASE-3000"}], etag)
    second = cas_put(s3, bucket, rows + [{"case": "CASE-3001"}], etag)     # same stale ETag
    p.check("with If-Match, the second writer on a stale ETag gets 412 instead of overwriting",
            first and not second)
    rows2, etag2 = read_table(s3, bucket)
    p.check("the loser re-reads and retries, and both findings survive",
            cas_put(s3, bucket, rows2 + [{"case": "CASE-3001"}], etag2)
            and {"CASE-3000", "CASE-3001"} <= {r["case"] for r in read_table(s3, bucket)[0]})

    stats = {"retries": 0}
    before = len(read_table(s3, bucket)[0])
    ok = run_threads(8, lambda i: add_finding(s3, bucket, {"case": f"CASE-40{i:02d}", "by": f"w{i}"}, stats))
    after = read_table(s3, bucket)[0]
    p.check("8 concurrent agents each add a finding: none is lost",
            all(ok) and len(after) == before + 8, f"{len(after) - before}/8 rows, {stats['retries']} retries")
    p.fact("cas_retries_under_8_writers", stats["retries"])

    p.step("C: one owner per case, and lease takeover")
    lease = "lab18/leases/CASE-1042.json"
    wins = run_threads(5, lambda i: claim(s3, bucket, lease, f"agent-{i}"))
    owner = json.loads(get_text(s3, lease, bucket=bucket))["owner"]
    p.check("five workers race for CASE-1042: exactly one claims it", sum(wins) == 1, f"owner {owner}")
    # The owner crashes. Its lease is rewritten as expired, then two workers try to take over.
    put_text(s3, lease, json.dumps({"owner": owner, "expires": time.time() - 1}), bucket=bucket)
    head = s3.head_object(Bucket=bucket, Key=lease)
    expired = json.loads(get_text(s3, lease, bucket=bucket))["expires"] < time.time()
    takers = run_threads(2, lambda i: claim(s3, bucket, lease, f"rescuer-{i}", etag=head["ETag"]))
    p.check("an expired lease is taken over by exactly one of two contenders",
            expired and sum(takers) == 1, json.loads(get_text(s3, lease, bucket=bucket))["owner"])
    return p.summary()


if __name__ == "__main__":
    standalone(run)
