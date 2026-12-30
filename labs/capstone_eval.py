"""Capstone -- all modules together, with an honest eval.

Run 1 investigates CASE-1042 cold and writes a finding, a closed memory
note with code-written recall keys, and a biography. Runs 2-4 work three
similar cases from memory. The eval scores recall on a labeled query set
(precision and recall, including no-hit and two-hit queries), measures the
cold-versus-warm step counts, and writes a report object to the bucket.
The model is a deterministic stub: the numbers prove the storage pattern,
not a real model's quality.
"""
import json, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import BUCKET, Proof, ensure_bucket, get_json, put_json, put_text, standalone
from labs.lab01_amnesia_tax import CASE_FACTS, investigate_cold
from labs.lab08_search_biography import search_memory

META = {
    "id": "12", "slug": "lab12", "title": "Capstone eval",
    "file": "labs/capstone_eval.py",
    "video": "All course videos", "deck": "All deck modules",
    "aistor": "The whole AIStor agentic stack in miniature: objects, a findings record, memory with recall "
              "keys, a biography, and a measured eval.",
    "concept": "Everything together, measured. Recall is scored on labeled queries (precision and recall), "
               "later cases start from memory, findings cite the recalled note by key, and the report is an "
               "object in the bucket.",
    "steps": [
        "Run 1 works CASE-1042 cold: finding, closed note with recall keys, biography.",
        "Seed seven more closed notes covering other case patterns.",
        "Score 10 labeled queries, including two no-hit queries and one two-hit query.",
        "Runs 2-4 work CASE-1043 to CASE-1045 warm and cite the recalled note by key.",
        "Write capstone/report.json with the scores and step counts.",
    ],
    "scope": "Small labeled set and a stub model. A real eval needs many labeled cases, held-out queries "
             "and a calibrated judge; this one shows the shape of that eval.",
    "say": "Measure recall on labeled queries, precision and recall both; don't assert that the agent "
           "remembers.",
    "break_it": [
        "Add a vague note that mentions 'refund' everywhere: precision drops on the refund query.",
        "Delete the retry note before runs 2-4: the warm runs fall back and the step saving vanishes.",
    ],
    "customer": "You can show a number for how well the agent recalls past cases, and watch it move when "
                "you change the memory design.",
}

BASE = "capstone"
MEM = f"{BASE}/memory/investigator/lifetime/"
NOTES = {
    "retry-pattern.md": "key:gateway-retry key:duplicate-charge -- check capture count before refunding",
    "address-change.md": "key:address-change -- verify identity first",
    "password-reset.md": "key:password-reset -- check recent email change",
    "chargeback-receipt.md": "key:chargeback -- ask for the original receipt",
    "refund-window.md": "key:refund-window key:refund -- refunds allowed within 120 days",
    "partial-refund.md": "key:partial-refund key:refund -- refund only the duplicate amount",
    "card-testing.md": "key:card-testing -- many small auths in a minute; block and review",
    "merchant-descriptor.md": "key:descriptor -- unknown descriptor; look up the merchant first",
}
LABELED = [  # (query, expected notes) -- the eval set
    ("key:gateway-retry", {"retry-pattern.md"}),
    ("key:duplicate-charge", {"retry-pattern.md"}),
    ("key:address-change", {"address-change.md"}),
    ("key:password-reset", {"password-reset.md"}),
    ("key:chargeback", {"chargeback-receipt.md"}),
    ("key:refund ", {"refund-window.md", "partial-refund.md"}),
    ("key:card-testing", {"card-testing.md"}),
    ("key:descriptor", {"merchant-descriptor.md"}),
    ("key:loyalty-points", set()),
    ("key:crypto-withdrawal", set()),
]


def score(s3, bucket):
    tp = fp = fn = exact = 0
    rows = []
    for query, expected in LABELED:
        got = {h.rsplit("/", 1)[-1] for h in search_memory(s3, query, bucket=bucket, prefix=MEM)["hits"]}
        tp += len(got & expected)
        fp += len(got - expected)
        fn += len(expected - got)
        exact += got == expected
        rows.append({"query": query, "expected": sorted(expected), "got": sorted(got), "ok": got == expected})
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    return {"precision": precision, "recall": recall, "exact": exact, "queries": len(LABELED), "rows": rows}


def warm_case(s3, case, bucket):
    """One search plus one read of the recalled note."""
    hits = search_memory(s3, "key:gateway-retry", bucket=bucket, prefix=MEM)["hits"]
    put_json(s3, f"{BASE}/findings/{case}.json",
             {"case": case, "decision": "verify capture count, then refund", "recalled": hits}, bucket=bucket)
    return {"steps": 1 + len(hits), "recalled": hits}


def run(s3, bucket=BUCKET):
    p = Proof("Capstone eval")
    ensure_bucket(s3, bucket)

    p.step("run 1: cold, then write what the next run needs")
    cold = investigate_cold()
    put_json(s3, f"{BASE}/findings/CASE-1042.json",
             {"case": "CASE-1042", "decision": CASE_FACTS[-1], "evidence": CASE_FACTS[:-1]}, bucket=bucket)
    for name, body in NOTES.items():
        put_text(s3, MEM + name, body, bucket=bucket, metadata={"status": "closed", "run-id": "run-001"})
    put_text(s3, f"{BASE}/biography/run-001.jsonl", "\n".join(json.dumps(e) for e in [
        {"type": "tool_call", "tool": "read_source"}] * cold["steps"] +
        [{"type": "tool_call", "tool": "write_finding"}]), bucket=bucket)

    p.step("score recall on the labeled set")
    s = score(s3, bucket)
    for r in s["rows"]:
        print(f"    {r['query']:24s} got={r['got']} expected={r['expected']} {'ok' if r['ok'] else 'MISS'}")
    p.check("recall precision measured", s["precision"] == 1.0, f"{s['precision']:.0%}")
    p.check("recall coverage measured", s["recall"] == 1.0, f"{s['recall']:.0%}")
    p.check("no-hit queries return nothing; the two-hit query returns both",
            all(r["ok"] for r in s["rows"] if len(r["expected"]) != 1), f"{s['exact']}/{s['queries']} exact")

    p.step("runs 2-4: warm from memory")
    warm = [warm_case(s3, c, bucket) for c in ("CASE-1043", "CASE-1044", "CASE-1045")]
    p.check("each later case starts from memory, not from zero",
            all(w["steps"] < cold["steps"] for w in warm),
            f"cold={cold['steps']} steps, warm={[w['steps'] for w in warm]}")
    f = get_json(s3, f"{BASE}/findings/CASE-1044.json", bucket=bucket)
    p.check("findings cite the recalled note by key", f["recalled"] == [MEM + "retry-pattern.md"])
    saved = 3 * cold["steps"] - sum(w["steps"] for w in warm)

    report = {"precision": s["precision"], "recall": s["recall"], "exact": s["exact"],
              "queries": s["queries"], "cold_steps": cold["steps"],
              "warm_steps": [w["steps"] for w in warm], "steps_saved": saved,
              "model": "deterministic stub"}
    put_json(s3, f"{BASE}/report.json", report, bucket=bucket)
    p.check("the eval report is stored as an object",
            get_json(s3, f"{BASE}/report.json", bucket=bucket)["steps_saved"] == saved, json.dumps(report))
    p.fact("recall_precision", f"{s['precision']:.0%}")
    p.fact("warm_steps_saved_over_3_cases", saved)
    return p.summary()


if __name__ == "__main__":
    standalone(run)
