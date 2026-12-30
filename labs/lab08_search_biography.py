"""Lab 08 -- Course videos 07-08 continued: scoped search, recall keys, biography.

Concepts: the search tool takes only a pattern -- code fixes the bucket and
prefix, so search never returns what the agent couldn't read; the pattern is
checked before it runs; recall keys are written by code at handoff, so a
model change doesn't break recall; a metadata-first search answers from HEAD
without opening every body; hits are scored by how many keys overlap; the
biography records every model and tool call, one object per event (safe to
append), with a sidecar summary, queryable by run; search sees current
versions while history sees earlier ones.
"""
import json, re, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import (BUCKET, CountingClient, Proof, ensure_bucket, get_json, get_text, head,
                    list_keys, list_versions, put_json, put_text, standalone)

META = {
    "id": "08", "slug": "lab08", "title": "Search, recall keys and biography",
    "file": "labs/lab08_search_biography.py",
    "video": "Course videos 07-08", "deck": "Deck Module 6 (Versions and search)",
    "aistor": "aimem search (regex over the mounted workspace, no new index) and aimem bio (OpenTelemetry "
              "spans per session). Here: scoped substring/regex search over S3 and a JSONL event log.",
    "concept": "The model supplies a pattern; code decides where search may look. Keys are written by code, "
               "so recall survives a model change. The biography is the record of every call in a run.",
    "steps": [
        "Write three notes with recall keys in metadata; plant a note in the reviewer's memory.",
        "Search by key: only the investigator's note comes back; the reviewer's never does.",
        "Refuse an unsafe regex before it runs.",
        "Search metadata first: same hits, no body reads; count the calls both ways.",
        "Score hits by key overlap: two shared keys outrank one.",
        "Record a run's biography one event per object, write the sidecar summary, query it.",
        "Edit a note: search finds only the current text; history still has the old one.",
    ],
    "scope": "Substring and regex search over a prefix. Vector or semantic search is a later layer; the "
             "scoping rule is the point. The biography is JSONL, not OpenTelemetry spans.",
    "say": "The model supplies a pattern; code decides where search may look, and the recall keys are "
           "written by code so a model swap doesn't break recall.",
    "break_it": [
        "Let search_memory take a prefix argument from the model and pass 'lab08/memory/': the reviewer's note leaks.",
        "Write the recall keys from the model's own wording (vary the spelling) and watch recall miss.",
    ],
    "customer": "Agents can search their own memory but nobody else's, and every call they made is on "
                "record for audit or debugging.",
}

BASE = "lab08"
MEMORY_PREFIX = f"{BASE}/memory/investigator/lifetime/"
MAX_PATTERN = 64
_NESTED_QUANT = re.compile(r"\([^)]*[+*][^)]*\)[+*{]")     # (a+)+ style


def check_pattern(pattern):
    if len(pattern) > MAX_PATTERN:
        return f"pattern longer than {MAX_PATTERN} characters; use a shorter key"
    if _NESTED_QUANT.search(pattern):
        return "nested repetition like (a+)+ can run for a very long time; simplify the pattern"
    try:
        re.compile(pattern)
    except re.error as e:
        return f"not a valid pattern: {e}"
    return None


def search_memory(s3, pattern, bucket=BUCKET, prefix=MEMORY_PREFIX):
    """Tool surface = pattern only. The prefix is fixed by code (the caller),
    never by the model, so search can't reach another agent's memory."""
    err = check_pattern(pattern)
    if err:
        return {"ok": False, "refusal": err}
    rx = re.compile(pattern, re.IGNORECASE)
    hits = [k for k in list_keys(s3, prefix, bucket=bucket)
            if rx.search(k) or rx.search(get_text(s3, k, bucket=bucket))]
    return {"ok": True, "hits": hits}


def search_metadata(s3, keys_wanted, bucket=BUCKET, prefix=MEMORY_PREFIX):
    """Metadata-first: HEAD each note and score by recall-key overlap.
    No body is opened; the agent reads only the winners."""
    scored = []
    for k in list_keys(s3, prefix, bucket=bucket):
        have = set(filter(None, head(s3, k, bucket=bucket)["Metadata"].get("recall-keys", "").split(",")))
        score = len(have & set(keys_wanted))
        if score:
            scored.append((score, k))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return scored


def recall_keys_for(case):
    """Keys by code: the harness standardises how an outcome is recorded."""
    keys = {f"case-{case['case'].lower()}"}
    keys |= {"cp-" + "-".join(n.lower().split()) for n in case["counterparty"].split(";") if n.strip()}
    keys.add(f"pattern-{case['pattern'].strip().lower()}")
    return sorted(keys)


# -- biography: one object per event, so appends never rewrite ---------------
def bio_event(s3, run_id, seq, event, bucket=BUCKET):
    return put_json(s3, f"{BASE}/biography/{run_id}/{seq:06d}.json",
                    {"run": run_id, "seq": seq, **event}, bucket=bucket)


def bio_close(s3, run_id, bucket=BUCKET):
    events = query_biography(s3, run_id, bucket=bucket)
    summary = {"run": run_id, "events": len(events),
               "by_type": {t: sum(1 for e in events if e["type"] == t) for t in {e["type"] for e in events}},
               "tools": sorted({e["tool"] for e in events if e.get("tool")}),
               "tokens": sum(e.get("tokens", 0) for e in events)}
    put_json(s3, f"{BASE}/biography/{run_id}/_summary.json", summary, bucket=bucket)
    return summary


def query_biography(s3, run_id, bucket=BUCKET):
    keys = sorted(k for k in list_keys(s3, f"{BASE}/biography/{run_id}/", bucket=bucket)
                  if not k.endswith("_summary.json"))
    return [get_json(s3, k, bucket=bucket) for k in keys]


def runs_that_called(s3, tool, bucket=BUCKET):
    runs = sorted({k.split("/")[2] for k in list_keys(s3, f"{BASE}/biography/", bucket=bucket)})
    return [r for r in runs if tool in get_json(s3, f"{BASE}/biography/{r}/_summary.json",
                                                bucket=bucket)["tools"]]


def run(s3, bucket=BUCKET):
    p = Proof("Lab 08 search and biography")
    ensure_bucket(s3, bucket)

    p.step("recall keys written by code")
    cases = {
        "retry-pattern.md": ({"case": "CASE-1042", "counterparty": "Acme Pay; Bolt Gateway",
                              "pattern": "double-capture"}, "Check capture count before refunding."),
        "acme-chargebacks.md": ({"case": "CASE-1031", "counterparty": "Acme Pay",
                                 "pattern": "chargeback"}, "Acme Pay chargebacks need the original receipt."),
        "address-change.md": ({"case": "CASE-1007", "counterparty": "Corner Shop",
                               "pattern": "account-takeover"}, "Verify identity before address changes."),
    }
    for name, (case, body) in cases.items():
        keys = recall_keys_for(case)
        put_text(s3, MEMORY_PREFIX + name, f"{body}\nrecall-keys: {', '.join(keys)}",
                 bucket=bucket, metadata={"recall-keys": ",".join(keys)})
    put_text(s3, f"{BASE}/memory/reviewer/lifetime/reviewer-only.md",
             "pattern-double-capture reviewer-only note", bucket=bucket)
    p.check("keys are standardised by code, whatever the wording",
            recall_keys_for({"case": "CASE-1042", "counterparty": " acme  PAY ;Bolt gateway",
                             "pattern": "Double-Capture "}) == recall_keys_for(cases["retry-pattern.md"][0]),
            ", ".join(recall_keys_for(cases["retry-pattern.md"][0])))

    p.step("scoped search")
    r = search_memory(s3, "pattern-double-capture", bucket=bucket)
    p.check("recall key finds the note", r["hits"] == [MEMORY_PREFIX + "retry-pattern.md"], str(r["hits"]))
    p.check("search cannot reach another agent's memory", all("reviewer" not in h for h in r["hits"]))
    rx = search_memory(s3, r"cp-acme-pay", bucket=bucket)
    p.check("a regex over the workspace finds both Acme notes", len(rx["hits"]) == 2)
    bad = ["(a+)+$", "x" * 80, "[unclosed"]
    refusals = [search_memory(s3, b, bucket=bucket) for b in bad]
    p.check("unsafe or invalid patterns are refused before they run",
            not any(r["ok"] for r in refusals), "; ".join(r["refusal"][:30] for r in refusals))

    p.step("metadata first, then score")
    cc = CountingClient(s3)
    want = recall_keys_for(cases["retry-pattern.md"][0])
    scored = search_metadata(cc, want, bucket=bucket)
    meta_gets = cc.total("get_object")
    cc.reset()
    search_memory(cc, "pattern-double-capture", bucket=bucket)
    body_gets = cc.total("get_object")
    p.check("metadata search opens no bodies; body search opens every note",
            meta_gets == 0 and body_gets == 3, f"GETs: metadata={meta_gets}, body={body_gets}")
    p.check("broader key overlap outranks one shared counterparty",
            [k.rsplit('/', 1)[-1] for _, k in scored] == ["retry-pattern.md", "acme-chargebacks.md"],
            ", ".join(f"{k.rsplit('/', 1)[-1]}={s}" for s, k in scored))

    p.step("biography")
    events = [
        {"type": "tool_call", "tool": "search_memory", "pattern": "pattern-double-capture"},
        {"type": "model_call", "purpose": "decide refund", "tokens": 412},
        {"type": "tool_call", "tool": "write_finding", "case": "CASE-1042"},
    ]
    for i, e in enumerate(events):
        bio_event(s3, "run-001", i, e, bucket=bucket)
    bio_event(s3, "run-002", 0, {"type": "tool_call", "tool": "search_memory"}, bucket=bucket)
    s1, _ = bio_close(s3, "run-001", bucket=bucket), bio_close(s3, "run-002", bucket=bucket)
    got = query_biography(s3, "run-001", bucket=bucket)
    p.check("biography is queryable by run, in call order",
            [e["type"] for e in got] == ["tool_call", "model_call", "tool_call"])
    p.check("sidecar summary counts calls and tokens",
            s1["events"] == 3 and s1["tokens"] == 412 and s1["by_type"]["tool_call"] == 2, json.dumps(s1))
    p.check("question across runs: which runs wrote a finding?",
            runs_that_called(s3, "write_finding", bucket=bucket) == ["run-001"])

    p.step("reach: search sees current, history sees earlier")
    key = MEMORY_PREFIX + "address-change.md"
    put_text(s3, key, "Verify identity and recent email change before address changes.", bucket=bucket,
             metadata={"recall-keys": "pattern-account-takeover"})
    p.check("search finds only the current wording",
            search_memory(s3, r"recent email change", bucket=bucket)["hits"] == [key] and
            search_memory(s3, r"^Verify identity before", bucket=bucket)["hits"] == [])
    old = [v for v in list_versions(s3, key, bucket=bucket) if not v["latest"]][0]
    p.check("history still has the earlier wording",
            "before address changes" in get_text(s3, key, bucket=bucket, version_id=old["version"]))
    return p.summary()


if __name__ == "__main__":
    standalone(run)
