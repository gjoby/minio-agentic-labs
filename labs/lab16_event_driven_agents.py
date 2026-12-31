"""Lab 16 -- Event-driven agents: real MinIO bucket notifications.

Use case: an agent should wake up when new evidence lands, not poll the
bucket. MinIO pushes an event for every write; the agent reads exactly
the version named in the event, and processes each (key, version) once
even when the event is delivered twice.

This lab uses MinIO's ListenBucketNotification API through the official
MinIO Python SDK (minio-py). It needs no notification target to be
configured on the server, so it runs on a bare community MinIO. For
production you would configure a durable target (webhook, Kafka, NATS,
AMQP, Postgres...) with a queue directory, which is what Lab 03's
"queue" pattern stands in for.

Honest scope: ListenBucketNotification is a MinIO extension, not AWS S3.
moto has no equivalent, so on moto the event-stream checks are skipped
with a reason and the idempotent processor is tested on its own.
"""
import json, os, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import (BUCKET, Proof, credentials, endpoint, ensure_bucket, error_code, get_text,
                    is_moto, put_json, put_text, standalone)

META = {
    "id": "16", "slug": "lab16", "title": "Event-driven agents: bucket notifications",
    "file": "labs/lab16_event_driven_agents.py",
    "video": "Use-case lab (Objects course: notifications)", "deck": "Deck Module 3 (Objects)",
    "aistor": "AIStor and MinIO bucket notifications (webhook, Kafka, NATS, AMQP, Postgres targets with a "
              "queue directory). Here: MinIO's ListenBucketNotification stream through minio-py.",
    "concept": "Agents should be triggered by data, not by polling. Each event names a key and a version; "
               "the agent reads that exact version and claims (key, version) once, so duplicate delivery "
               "and later overwrites can't make it process the wrong thing or the same thing twice.",
    "steps": [
        "Open a notification stream on lab16/inbox/ for *.md creates and removes.",
        "Write probe objects until one comes back as an event, so the stream is known to be live.",
        "Upload three evidence notes and one .tmp scratch file.",
        "Receive one event per .md upload, each carrying a key and a version ID; the .tmp file is filtered.",
        "Overwrite one note after its event: the agent still reads the version the event named.",
        "Deliver an event twice: a create-only claim object (If-None-Match) makes the second a no-op.",
        "Delete a note: the stream reports the delete marker, so the agent can retract its finding.",
    ],
    "scope": "The lab waits for a probe event instead of a fixed sleep (v3.1), so a slow server can't make "
             "it miss events. ListenBucketNotification is MinIO-specific and in-memory: if the agent is down it misses "
             "events. Durable delivery needs a configured target with a queue directory. On moto the "
             "stream checks are skipped and only the idempotent processor runs.",
    "say": "I wire agents to bucket notifications instead of polling: every event names an exact version, "
           "and a create-only claim object makes duplicate deliveries harmless.",
    "break_it": [
        "Read the latest version instead of event['version']: the overwrite check fails.",
        "Drop IfNoneMatch from claim(): the duplicate delivery is processed twice.",
    ],
    "customer": "Your agents start working seconds after a document lands, and an outage or a retry storm "
                "can't make them double-process, because the storage itself enforces once-per-version.",
}

INBOX = "lab16/inbox/"
CLAIMS = "lab16/claims/"
FINDINGS = "lab16/findings/"


def available():
    try:
        import minio  # noqa: F401
        return True
    except ImportError:
        return False


def claim(s3, bucket, key, version):
    """Create-only claim: the first worker to write the claim object wins.
    Returns True if this call claimed it, False if someone already had."""
    try:
        s3.put_object(Bucket=bucket, Key=f"{CLAIMS}{key.replace('/', '_')}@{version}",
                      Body=b"claimed", IfNoneMatch="*")
        return True
    except s3.exceptions.ClientError as e:
        if error_code(e) in ("PreconditionFailed", "412"):
            return False
        raise


def process(s3, bucket, event):
    """The agent's handler: read the exact version, write a finding, once."""
    if not claim(s3, bucket, event["key"], event["version"]):
        return "duplicate"
    text = get_text(s3, event["key"], bucket=bucket, version_id=event["version"])
    put_json(s3, f"{FINDINGS}{event['key'].rsplit('/', 1)[-1]}.json",
             {"source": event["key"], "version": event["version"], "summary": text[:80]}, bucket=bucket)
    return "processed"


PROBE = INBOX + "_ready/"


def is_probe(record):
    return record["key"].startswith(PROBE)


def wait_until_listening(s3, bucket, lst, timeout=15.0, every=0.25):
    """v3.1: instead of sleeping a fixed time, write small probe objects until the
    stream returns one. Returns (ready, probes_written). A slow server just takes
    more probes; it can't make the lab miss the real events."""
    deadline, n = time.time() + timeout, 0
    while time.time() < deadline and lst.error is None:
        put_text(s3, f"{PROBE}probe-{n}.md", "readiness probe", bucket=bucket)
        n += 1
        end = time.time() + every
        while time.time() < end:
            if any(is_probe(r) for r in lst.records):
                return True, n
            time.sleep(0.02)
    return False, n


class Listener(threading.Thread):
    """Collects records from MinIO's notification stream in the background."""

    def __init__(self, bucket, events, until):
        super().__init__(daemon=True)
        self.bucket, self.events_filter, self.until = bucket, events, until
        self.records, self.error = [], None

    def run(self):
        from minio import Minio
        from urllib.parse import urlsplit
        u = urlsplit(endpoint())
        ak, sk = credentials()
        m = Minio(u.netloc, access_key=ak, secret_key=sk, secure=u.scheme == "https")
        try:
            with m.listen_bucket_notification(self.bucket, prefix=INBOX, suffix=".md",
                                              events=self.events_filter) as stream:
                for ev in stream:
                    for r in ev.get("Records", []):
                        self.records.append({"name": r["eventName"], "key": r["s3"]["object"]["key"],
                                             "version": r["s3"]["object"].get("versionId"),
                                             "t": time.time()})
                    if self.until(self.records):
                        return
        except Exception as e:                       # surface, never hide
            self.error = e


def run(s3, bucket=BUCKET):
    p = Proof("Lab 16 event-driven agents")
    ensure_bucket(s3, bucket)

    if is_moto():
        p.skip("the notification stream checks", "moto has no ListenBucketNotification; run on MinIO")
        v = put_text(s3, INBOX + "solo.md", "evidence v1", bucket=bucket)
        ev = {"key": INBOX + "solo.md", "version": v}
        p.check("the handler processes a new (key, version) once and skips the duplicate",
                process(s3, bucket, ev) == "processed" and process(s3, bucket, ev) == "duplicate")
        return p.summary()

    p.step("open the stream, then write")
    want = 5          # 3 creates + 1 overwrite + 1 delete marker
    lst = Listener(bucket, ["s3:ObjectCreated:*", "s3:ObjectRemoved:*"],
                   lambda r: sum(1 for x in r if not is_probe(x)) >= want)
    lst.start()
    ready, probes = wait_until_listening(s3, bucket, lst)
    p.check("the stream is confirmed live before any evidence is written (a probe event came back)",
            ready, f"{probes} probe write(s)" + (f", listener error {lst.error}" if lst.error else ""))
    lst.records[:] = [r for r in lst.records if not is_probe(r)]
    t0 = time.time()
    versions = {}
    for name, body in [("auth.md", "one authorization at 10:00"),
                       ("captures.md", "two captures, 10:00 and 10:01"),
                       ("retry.md", "gateway retried after a timeout")]:
        versions[name] = put_text(s3, INBOX + name, body, bucket=bucket)
    put_text(s3, INBOX + "scratch.tmp", "agent scratch, not evidence", bucket=bucket)
    deadline = time.time() + 15
    while len(lst.records) < 3 and time.time() < deadline and lst.error is None:
        time.sleep(0.1)
    creates = [r for r in lst.records if r["name"].startswith("s3:ObjectCreated")]
    p.check("one event per evidence upload; the .tmp scratch file is filtered out",
            sorted(r["key"].rsplit("/", 1)[-1] for r in creates[:3]) == ["auth.md", "captures.md", "retry.md"],
            f"{len(creates)} create events" + (f", listener error {lst.error}" if lst.error else ""))
    p.check("every event names the exact version it is about",
            all(r["version"] == versions[r["key"].rsplit("/", 1)[-1]] for r in creates[:3]))
    if creates:
        p.fact("first_event_latency_ms", int((creates[0]["t"] - t0) * 1000))

    p.step("the agent processes events by version")
    ev = next(r for r in creates if r["key"].endswith("captures.md"))
    put_text(s3, INBOX + "captures.md", "EDITED LATER: three captures", bucket=bucket)
    first = process(s3, bucket, ev)
    finding = json.loads(get_text(s3, FINDINGS + "captures.md.json", bucket=bucket))
    p.check("the agent reads the version the event named, not the later overwrite",
            first == "processed" and "two captures" in finding["summary"], finding["summary"])
    p.check("a duplicate delivery of the same event is a no-op", process(s3, bucket, ev) == "duplicate")

    p.step("overwrite and delete produce their own events")
    s3.delete_object(Bucket=bucket, Key=INBOX + "retry.md")
    deadline = time.time() + 15
    while len(lst.records) < want and time.time() < deadline and lst.error is None:
        time.sleep(0.1)
    later = [r for r in lst.records if r["key"].endswith("captures.md")]
    p.check("the overwrite arrives as a new event with a new version, so it is new work",
            len(later) == 2 and later[0]["version"] != later[1]["version"]
            and process(s3, bucket, later[1]) == "processed")
    removed = [r for r in lst.records if r["name"].startswith("s3:ObjectRemoved")]
    p.check("a delete arrives as a delete-marker event the agent can act on",
            any("DeleteMarkerCreated" in r["name"] and r["key"].endswith("retry.md") for r in removed),
            ", ".join(r["name"] for r in removed) or "no remove events")
    p.fact("events_received", len(lst.records))
    return p.summary()


if __name__ == "__main__":
    standalone(run)
