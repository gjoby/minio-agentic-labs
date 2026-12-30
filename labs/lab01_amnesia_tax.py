"""Lab 01 -- Module 01: Agentic design. The amnesia tax, measured.

Concept: a cold-start agent re-derives what an earlier run already knew,
paying in steps and tokens. Harness state should carry only routing data
and pointers; the substance lives in storage. Across many cases the tax
compounds, and the seventh best practice (Evolution) says each run should
improve the procedure the next run uses.

Scenario (used by every lab): an investigator agent works case CASE-1042,
a payment dispute; a reviewer agent checks its work. The "model" is a
deterministic stub -- no LLM, no API key -- so every number is
reproducible. Steps and tokens are counted, not claimed from a real model.
"""
import json, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import (BUCKET, Proof, ensure_bucket, exists, get_json, get_text,
                    list_versions, put_json, put_text, standalone)

META = {
    "id": "01", "slug": "lab01", "title": "Agentic design: the amnesia tax",
    "file": "labs/lab01_amnesia_tax.py",
    "video": "Course video 01", "deck": "Deck Module 1 (Agentic design)",
    "aistor": "Any AIStor store (Objects or Memory). The pattern is product-neutral: state outlives compute.",
    "concept": "A cold-start agent re-derives what an earlier run knew. Harness state carries pointers; "
               "the substance lives in storage. The tax compounds across cases, and Evolution means each "
               "run improves the procedure the next run reads.",
    "steps": [
        "Run the investigator cold on CASE-1042: 4 steps, re-reading every source.",
        "Write the finding to the bucket; harness state keeps only case, status and a pointer.",
        "Run warm: 1 step, same conclusion. Check the harness state stays under 512 bytes.",
        "Repeat for 5 cases: compare the cumulative cold cost against warm.",
        "Point the harness at a missing finding: it falls back to cold instead of crashing.",
        "Evolution: run 1 writes procedure v1, run 2 improves it to v2, run 3 follows v2; v1 stays in history.",
    ],
    "scope": "Deterministic stub with counted steps and simulated tokens. The numbers prove the storage "
             "pattern, not a real model's quality or cost.",
    "say": "I measured the amnesia tax on a case agent: storage turned a 4-step re-derivation into a "
           "1-step recall, and across five cases that is 15 steps saved.",
    "break_it": [
        "Put the whole finding text into harness-state.json and watch the size check fail.",
        "Delete lab01/procedures/refund.md between run 2 and run 3: run 3 should fall back to the built-in procedure.",
    ],
    "customer": "Your agents already pay this tax every time a run restarts. Putting state in object "
                "storage turns a re-derivation into one read, and the saving grows with every case.",
}

CASE_FACTS = [
    "customer reported duplicate charge on 2026-12-20",
    "gateway log shows one authorization, two captures",
    "second capture came from a retry after a timeout",
    "refund of the duplicate capture is the correct remedy",
]
TOKENS_PER_SOURCE_WORD = 40      # simulated context cost of re-reading a source
TOKENS_PER_FINDING_WORD = 4      # simulated cost of reading a short finding
STATE_BYTES_LIMIT = 512


def investigate_cold(facts=CASE_FACTS):
    """No storage: every run re-reads every source and re-derives facts."""
    steps, tokens = 0, 0
    for fact in facts:
        steps += 1
        tokens += len(fact.split()) * TOKENS_PER_SOURCE_WORD
    return {"steps": steps, "tokens": tokens, "conclusion": facts[-1], "mode": "cold"}


def investigate_warm(s3, state_key, bucket=BUCKET, facts=CASE_FACTS):
    """With storage: harness state holds a pointer; one read gets the finding.
    A dangling pointer is not an error the model sees: fall back to cold."""
    state = get_json(s3, state_key, bucket=bucket)
    if not exists(s3, state["finding_pointer"], bucket=bucket):
        result = investigate_cold(facts)
        result["mode"] = "cold-fallback"
        result["state"] = state
        return result
    finding = get_json(s3, state["finding_pointer"], bucket=bucket)
    return {"steps": 1,
            "tokens": len(finding["conclusion"].split()) * TOKENS_PER_FINDING_WORD,
            "conclusion": finding["conclusion"], "state": state, "mode": "warm"}


def record_finding(s3, case, facts, base, bucket=BUCKET):
    put_json(s3, f"{base}/findings/{case}.json",
             {"case": case, "conclusion": facts[-1], "evidence": facts[:-1]},
             bucket=bucket)
    state = {"case": case, "status": "investigated",
             "finding_pointer": f"{base}/findings/{case}.json"}
    put_json(s3, f"{base}/state/{case}.json", state, bucket=bucket)
    return state


# -- Evolution: the procedure is data, improved by runs ---------------------
BUILTIN_PROCEDURE = ["read evidence", "refund duplicate capture"]


def load_procedure(s3, key, bucket=BUCKET):
    if not exists(s3, key, bucket=bucket):
        return BUILTIN_PROCEDURE, "builtin"
    return [l[2:] for l in get_text(s3, key, bucket=bucket).splitlines()
            if l.startswith("- ")], "stored"


def improve_procedure(s3, key, steps, lesson, run_id, bucket=BUCKET):
    body = "# Refund procedure\n" + "\n".join(f"- {s}" for s in steps)
    return put_text(s3, key, body, bucket=bucket,
                    metadata={"run-id": run_id, "lesson": lesson})


def run(s3, bucket=BUCKET):
    p = Proof("Lab 01 amnesia tax")
    ensure_bucket(s3, bucket)
    base = "lab01"

    p.step("one case: cold versus warm")
    cold = investigate_cold()
    record_finding(s3, "CASE-1042", CASE_FACTS, base, bucket=bucket)
    warm = investigate_warm(s3, f"{base}/state/CASE-1042.json", bucket=bucket)
    p.check("cold and warm reach the same conclusion",
            cold["conclusion"] == warm["conclusion"], warm["conclusion"])
    p.check("warm run takes fewer steps", warm["steps"] < cold["steps"],
            f"cold={cold['steps']} steps, warm={warm['steps']} step")
    p.check("warm run spends fewer tokens", warm["tokens"] < cold["tokens"],
            f"cold={cold['tokens']}, warm={warm['tokens']} simulated tokens")
    p.check("harness state carries pointers, not substance",
            set(warm["state"]) == {"case", "status", "finding_pointer"},
            "state keys: " + ", ".join(sorted(warm["state"])))
    size = len(json.dumps(warm["state"]).encode())
    p.check(f"harness state stays under {STATE_BYTES_LIMIT} bytes", size < STATE_BYTES_LIMIT,
            f"{size} bytes")
    p.fact("amnesia_tax_steps_per_cold_run", cold["steps"] - warm["steps"])
    p.fact("amnesia_tax_tokens_per_cold_run", cold["tokens"] - warm["tokens"])

    p.step("five cases: the tax compounds")
    cases = [f"CASE-10{40 + i}" for i in range(5)]
    cold_total = sum(investigate_cold()["steps"] for _ in cases)
    warm_total = 0
    for c in cases:
        record_finding(s3, c, CASE_FACTS, base, bucket=bucket)
        warm_total += investigate_warm(s3, f"{base}/state/{c}.json", bucket=bucket)["steps"]
    p.check("across 5 cases the warm path saves steps on every case",
            cold_total - warm_total == len(cases) * (cold["steps"] - 1),
            f"cold={cold_total} steps, warm={warm_total}, saved={cold_total - warm_total}")
    p.fact("five_case_steps_saved", cold_total - warm_total)

    p.step("a dangling pointer falls back instead of crashing")
    put_json(s3, f"{base}/state/CASE-1099.json",
             {"case": "CASE-1099", "status": "investigated",
              "finding_pointer": f"{base}/findings/CASE-1099-missing.json"}, bucket=bucket)
    fb = investigate_warm(s3, f"{base}/state/CASE-1099.json", bucket=bucket)
    p.check("missing finding falls back to a cold run with the same answer",
            fb["mode"] == "cold-fallback" and fb["conclusion"] == CASE_FACTS[-1], fb["mode"])

    p.step("Evolution: each run improves the procedure the next run uses")
    proc_key = f"{base}/procedures/refund.md"
    steps1, src1 = load_procedure(s3, proc_key, bucket=bucket)
    v1 = improve_procedure(s3, proc_key, steps1, "first written down", "run-001", bucket=bucket)
    steps2 = steps1[:1] + ["check capture count"] + steps1[1:]
    v2 = improve_procedure(s3, proc_key, steps2, "double-capture needs a count check",
                           "run-002", bucket=bucket)
    steps3, src3 = load_procedure(s3, proc_key, bucket=bucket)
    p.check("run 1 starts from the built-in procedure", src1 == "builtin")
    p.check("run 3 follows the procedure run 2 improved",
            src3 == "stored" and "check capture count" in steps3, " -> ".join(steps3))
    hist = [v["version"] for v in list_versions(s3, proc_key, bucket=bucket)]
    p.check("the earlier procedure stays in version history", hist[:2] == [v2, v1],
            f"{len(hist)} versions")
    return p.summary()


if __name__ == "__main__":
    standalone(run)
