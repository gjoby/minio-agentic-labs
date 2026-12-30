"""Lab 02 -- Module 02: Agentic data and memory. Match data to storage by shape.

Concept: agents create five kinds of data worth more than one run --
working files and artifacts, harness state, knowledge, decisions, secrets.
The placement rule: the file format doesn't decide; how agents and
middleware will access the data does. Documents go to Objects, rows to
Tables (here JSONL objects), workspace notes to a Memory prefix, and
secrets never enter the bucket. One kind can have more than one good home
(findings as a table or as memory), so settle overlaps by access pattern.
"""
import json, re, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import (BUCKET, CountingClient, Proof, ensure_bucket, get_json, get_text,
                    head, list_keys, put_json, put_text, standalone)

META = {
    "id": "02", "slug": "lab02", "title": "Data shapes: route by shape",
    "file": "labs/lab02_data_shapes.py",
    "video": "Course video 02", "deck": "Deck Module 2 (Agentic data and memory)",
    "aistor": "AIStor Objects for documents, AIStor Tables for rows, AIStor Memory for workspace notes, "
              "the Memory vault for secrets. Here: prefixes in one versioned bucket, routed in code.",
    "concept": "Classify the shape (unstructured, rows, agent work), pick the store, then settle overlaps by "
               "access pattern. Secrets get no bucket destination at all, and a scanner refuses any write "
               "that looks like one.",
    "steps": [
        "Route each of the five kinds; an unknown kind is refused.",
        "Store an artifact, a knowledge doc, a decision row and a memory note, each tagged with its kind in metadata.",
        "Store findings two ways: one object per case, and one table of rows.",
        "Count the reads a cross-case question needs in each layout.",
        "Try to write a note that contains an access key: the secret scanner refuses it.",
        "Scan every object: the secret value from the environment appears nowhere.",
    ],
    "scope": "Routing and the secret scanner run in code. At scale, bucket policies and a server-side "
             "scanner enforce the same rules. The scanner uses a few common shapes; it is not a full DLP tool.",
    "say": "Match data to Objects, Tables or Memory by how agents will read it, not by file format; "
           "secrets get no bucket destination at all.",
    "break_it": [
        "Add a sixth kind to the samples without a route: the router raises before anything is written.",
        "Change the findings question to one case only, and compare the read counts again.",
    ],
    "customer": "Most teams put everything in one place and pay for it later. Decide by access pattern: "
                "documents by key, rows by query, notes by search, and secrets in a vault.",
}

# kind -> (destination prefix, why). Secrets deliberately have no destination.
ROUTES = {
    "artifact":  ("objects/artifacts/", "documents are read whole, by key"),
    "knowledge": ("objects/knowledge/", "reference docs, versioned, filtered by metadata"),
    "decision":  ("tables/decisions/",  "rows: queried and compared across runs"),
    "note":      ("memory/investigator/lifetime/", "workspace memory, recalled by search"),
    "state":     ("state/",             "harness state: small, pointers only"),
    "secret":    (None, "secrets live in the environment or a vault, never the bucket"),
}

# A few common secret shapes. Real DLP covers far more; the point is the gate.
SECRET_PATTERNS = [
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),                       # AWS-style access key id
    re.compile(r"(?i)\b(secret|password|passwd|api[_-]?key)\s*[:=]\s*\S{6,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]


def route(kind):
    if kind not in ROUTES:
        raise ValueError(f"unknown data kind: {kind}. Known: {', '.join(ROUTES)}")
    return ROUTES[kind]


def looks_like_secret(text):
    return any(p.search(text) for p in SECRET_PATTERNS)


def safe_put(s3, key, text, bucket=BUCKET, metadata=None):
    """Every write goes through the scanner first."""
    if looks_like_secret(text):
        return {"ok": False, "refusal": "this text looks like a credential; nothing was written. "
                                        "Next step: keep the value in the environment or vault and "
                                        "store only its name."}
    return {"ok": True, "version": put_text(s3, key, text, bucket=bucket, metadata=metadata)}


def run(s3, bucket=BUCKET):
    p = Proof("Lab 02 data shapes")
    ensure_bucket(s3, bucket)
    base = "lab02"

    p.step("route by shape")
    try:
        route("spreadsheet-ish")
        p.check("unknown kind refused", False)
    except ValueError as e:
        p.check("unknown kind refused before anything is written", True, str(e)[:60])

    samples = {
        "artifact": ("case-1042-report.md", "# CASE-1042\nDuplicate capture confirmed."),
        "knowledge": ("refund-policy.md", "Duplicate captures are refunded in full."),
        "note": ("retry-pattern.md", "Gateway retries after timeout can double-capture."),
    }
    for kind, (name, body) in samples.items():
        prefix, _ = route(kind)
        r = safe_put(s3, f"{base}/{prefix}{name}", body, bucket=bucket, metadata={"kind": kind})
        assert r["ok"], r
    rows = [{"case": "CASE-1042", "decision": "refund duplicate capture", "run": "run-001"}]
    put_text(s3, f"{base}/tables/decisions/decisions.jsonl",
             "\n".join(json.dumps(r) for r in rows), bucket=bucket, metadata={"kind": "decision"})

    everything = list_keys(s3, f"{base}/", bucket=bucket)
    p.check("artifact stored as an object", f"{base}/objects/artifacts/case-1042-report.md" in everything)
    p.check("decision stored as a table row", "refund duplicate capture" in
            get_text(s3, f"{base}/tables/decisions/decisions.jsonl", bucket=bucket))
    p.check("note stored under the memory prefix",
            f"{base}/memory/investigator/lifetime/retry-pattern.md" in everything)
    kinds = {k: head(s3, k, bucket=bucket)["Metadata"].get("kind") for k in everything}
    p.check("every object says its kind in metadata, readable without opening it",
            all(kinds.values()), ", ".join(sorted(set(kinds.values()))))

    p.step("one kind, two good homes: findings as objects versus a table")
    cases = [f"CASE-10{40 + i}" for i in range(8)]
    for i, c in enumerate(cases):
        put_json(s3, f"{base}/objects/findings/{c}.json",
                 {"case": c, "verdict": "confirmed" if i % 3 else "open"}, bucket=bucket)
    put_text(s3, f"{base}/tables/findings/findings.jsonl",
             "\n".join(json.dumps({"case": c, "verdict": "confirmed" if i % 3 else "open"})
                       for i, c in enumerate(cases)), bucket=bucket)
    cc = CountingClient(s3)
    open_obj = []
    for k in list_keys(cc, f"{base}/objects/findings/", bucket=bucket):
        rec = get_json(cc, k, bucket=bucket)          # one GET per case
        if rec["verdict"] == "open":
            open_obj.append(rec["case"])
    reads_objects = cc.total("get_object", "list_objects_v2")
    cc.reset()
    open_tab = [r["case"] for r in map(json.loads, get_text(
        cc, f"{base}/tables/findings/findings.jsonl", bucket=bucket).splitlines())
        if r["verdict"] == "open"]
    reads_table = cc.total("get_object", "list_objects_v2")
    p.check("both layouts answer 'which cases are open?' the same way",
            sorted(open_obj) == sorted(open_tab), ", ".join(sorted(open_tab)))
    p.check("the cross-case question costs fewer reads as a table",
            reads_table < reads_objects, f"objects={reads_objects} calls, table={reads_table}")
    p.fact("cross_case_reads_objects_vs_table", f"{reads_objects} vs {reads_table}")

    p.step("secrets never enter the bucket")
    prefix, why = route("secret")
    p.check("secrets have no bucket destination", prefix is None, why)
    leaked = safe_put(s3, f"{base}/memory/investigator/lifetime/creds.md",
                      "gateway creds: AKIAIOSFODNN7EXAMPLE", bucket=bucket)
    p.check("a note holding an access key is refused with a next step",
            not leaked["ok"] and "Next step" in leaked["refusal"])
    p.check("a plain note that only names the secret is allowed",
            safe_put(s3, f"{base}/memory/investigator/lifetime/creds-pointer.md",
                     "gateway creds live in env var GATEWAY_KEY", bucket=bucket)["ok"])
    os.environ["LAB02_DEMO_SECRET"] = "not-a-real-secret"
    everything = list_keys(s3, f"{base}/", bucket=bucket)
    bodies = " ".join(get_text(s3, k, bucket=bucket) for k in everything)
    p.check("secret values appear nowhere in the bucket",
            "not-a-real-secret" not in bodies and "AKIAIOSFODNN7EXAMPLE" not in bodies,
            f"{len(everything)} objects scanned")
    for kind, (_, why) in ROUTES.items():
        print(f"  {kind:10s} -> {why}")
    return p.summary()


if __name__ == "__main__":
    standalone(run)
