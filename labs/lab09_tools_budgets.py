"""Lab 09 -- Course videos 09-10: Tools for agents. Budgets, caps, refusals, outages.

Concepts: enforce call budgets inside the tool and say what is left (and
keep the count in storage so a restart doesn't reset it); cap rows and
characters, say more matched and name the narrower query; a missing
document gets a plain "not found" with what to try next; refusals name the
next step; when storage is down the harness stops the run cleanly instead
of looping; unbounded output is a separate, deliberate tool.
"""
import json, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from botocore.config import Config
from botocore.exceptions import ClientError, EndpointConnectionError, ConnectTimeoutError
import boto3
from common import (BUCKET, Proof, ensure_bucket, exists, get_json, get_text, list_keys,
                    put_json, put_text, standalone)

META = {
    "id": "09", "slug": "lab09", "title": "Tools: budgets, caps, refusals, outages",
    "file": "labs/lab09_tools_budgets.py",
    "video": "Course videos 09-10", "deck": "Deck Module 7 (Tools)",
    "aistor": "Product-neutral harness pattern. Storage holds the budget counter so it survives restarts.",
    "concept": "Bound the model in the tool, not the prompt. Show what is left and what the last call cost. "
               "Cap output and name the narrower query. Say plainly when something is missing or not "
               "allowed. Stop cleanly when storage is down.",
    "steps": [
        "Search 6 cases with a 2-row cap: the tool says 4 more matched and names the narrower query.",
        "Every result reports budget left and the call's cost; text over the character cap is cut with a note.",
        "Restart the tool: the budget count continues from storage, it does not reset.",
        "Spend the budget: the next call is refused with the next step.",
        "Ask for a missing document: 'not found' with similar names to try.",
        "Point the tool at storage that is down: the harness stops the run after one failed call.",
        "The unbounded export is a separate tool, and the search tool refuses to act as one.",
    ],
    "scope": "The outage is simulated with an endpoint nobody listens on. A real harness would also "
             "reschedule the run; here it records why it stopped.",
    "say": "Bound the model in the tool: budgets and caps the prompt can't talk its way past, and a "
           "clean stop when storage is down.",
    "break_it": [
        "Keep the budget in memory only (skip _save) and restart the tool: the budget resets.",
        "Raise max_rows to 100: the 'more matched' hint disappears and context fills up.",
    ],
    "customer": "Your agents can't run up a bill or flood their context, and when a dependency is down "
                "they stop and say why instead of retrying forever.",
}

BASE = "lab09"


class BudgetedSearch:
    """A tool that bounds the model: budget, row cap, character cap."""

    def __init__(self, s3, run_id, budget=3, max_rows=2, max_chars=120, bucket=BUCKET):
        self.s3, self.bucket, self.run_id = s3, bucket, run_id
        self.budget, self.max_rows, self.max_chars = budget, max_rows, max_chars
        self.state_key = f"{BASE}/budgets/{run_id}.json"

    def _calls(self):
        return get_json(self.s3, self.state_key, bucket=self.bucket)["calls"] \
            if exists(self.s3, self.state_key, bucket=self.bucket) else 0

    def _save(self, calls):
        put_json(self.s3, self.state_key, {"run": self.run_id, "calls": calls}, bucket=self.bucket)

    def search_cases(self, status=None, unbounded=False):
        if unbounded:
            return {"ok": False, "refusal": "this tool always caps output. Next step: call "
                                            "export_cases() if you really need every row."}
        try:
            calls = self._calls()
            if calls >= self.budget:
                return {"ok": False, "budget_left": 0,
                        "refusal": "call budget used up (0 left). Next step: decide with the "
                                   "evidence you have, or hand off."}
            rows = [json.loads(l) for l in get_text(self.s3, f"{BASE}/tables/cases.jsonl",
                                                     bucket=self.bucket).splitlines() if l]
        except (EndpointConnectionError, ConnectTimeoutError) as e:
            return {"ok": False, "stop": True, "refusal": f"storage unavailable ({type(e).__name__}). "
                                                          "The run should stop and be rescheduled."}
        self._save(calls + 1)
        matched = [r for r in rows if status is None or r["status"] == status]
        page = matched[: self.max_rows]
        text = json.dumps(page)
        result = {"ok": True, "rows": page, "matched": len(matched),
                  "budget_left": self.budget - calls - 1, "cost": {"rows_scanned": len(rows)}}
        if len(text) > self.max_chars:
            result["text"] = text[: self.max_chars] + f" [cut: {len(text) - self.max_chars} more characters]"
        else:
            result["text"] = text
        if len(matched) > len(page):
            result["more"] = (f"{len(matched) - len(page)} more matched. Narrower query: "
                              f"search_cases(status='open') or filter by case id.")
        return result


def export_cases(s3, bucket=BUCKET):
    """Unbounded output is a deliberate, separate tool, never the default."""
    return [json.loads(l) for l in get_text(s3, f"{BASE}/tables/cases.jsonl", bucket=bucket).splitlines() if l]


def read_document(s3, doc_id, bucket=BUCKET):
    key = f"{BASE}/docs/{doc_id}.md"
    try:
        return {"ok": True, "text": get_text(s3, key, bucket=bucket)}
    except ClientError:
        near = [k.rsplit("/", 1)[-1][:-3] for k in list_keys(s3, f"{BASE}/docs/", bucket=bucket)
                if doc_id.split("-")[0] in k]
        return {"ok": False, "refusal": f"no document '{doc_id}'. It may not exist or the id may be "
                                        f"mistyped. Try one of: {', '.join(near) or 'search_cases()'}."}


def harness(tool, plan):
    """Runs a plan of calls; stops at the first call that says stop."""
    log = []
    for args in plan:
        r = tool.search_cases(**args)
        log.append(r)
        if r.get("stop"):
            return {"status": "stopped", "why": r["refusal"], "calls": len(log)}
    return {"status": "done", "calls": len(log)}


def run(s3, bucket=BUCKET):
    p = Proof("Lab 09 tool budgets and caps")
    ensure_bucket(s3, bucket)
    cases = [{"case": f"CASE-104{i}", "status": "open" if i % 2 else "closed",
              "summary": "duplicate capture after gateway timeout retry"} for i in range(6)]
    put_text(s3, f"{BASE}/tables/cases.jsonl", "\n".join(json.dumps(c) for c in cases), bucket=bucket)
    put_text(s3, f"{BASE}/docs/CASE-1042-notes.md", "Two captures, one authorization.", bucket=bucket)

    p.step("caps and feedback")
    tool = BudgetedSearch(s3, "run-001", budget=3, max_rows=2, bucket=bucket)
    r = tool.search_cases()
    p.check("rows are capped", len(r["rows"]) == 2, f"matched={r['matched']}")
    p.check("tool says more matched and names the narrower query",
            "4 more matched" in r.get("more", "") and "status='open'" in r["more"])
    p.check("tool reports budget left and what the call cost",
            r["budget_left"] == 2 and r["cost"]["rows_scanned"] == 6)
    p.check("text over the character cap is cut with a note", "[cut:" in r["text"], r["text"][-30:])

    p.step("the budget survives a restart")
    restarted = BudgetedSearch(s3, "run-001", budget=3, max_rows=2, bucket=bucket)
    r2 = restarted.search_cases(status="open")
    p.check("a restarted tool continues the count from storage", r2["budget_left"] == 1)
    restarted.search_cases(status="closed")
    refused = restarted.search_cases()
    p.check("budget enforced inside the tool", not refused["ok"] and refused["budget_left"] == 0)
    p.check("refusal names the next step", "Next step" in refused["refusal"], refused["refusal"][:70] + "...")
    p.check("another run has its own budget",
            BudgetedSearch(s3, "run-002", bucket=bucket).search_cases()["budget_left"] == 2)

    p.step("missing documents and unbounded output")
    miss = read_document(s3, "CASE-1042-note", bucket=bucket)
    p.check("a missing document says not found and suggests what to try",
            not miss["ok"] and "CASE-1042-notes" in miss["refusal"], miss["refusal"])
    p.check("the search tool refuses to act as an unbounded export",
            "export_cases" in tool.search_cases(unbounded=True)["refusal"])
    p.check("the separate export tool returns every row on purpose", len(export_cases(s3, bucket=bucket)) == 6)

    p.step("outage: stop, don't loop")
    down = boto3.client("s3", endpoint_url="http://127.0.0.1:1", aws_access_key_id="x",
                        aws_secret_access_key="x", region_name="us-east-1",
                        config=Config(retries={"max_attempts": 1}, connect_timeout=1))
    result = harness(BudgetedSearch(down, "run-003", bucket=bucket), [{}, {"status": "open"}, {}])
    p.check("storage outage stops the run after one call, with the reason",
            result["status"] == "stopped" and result["calls"] == 1, result.get("why", "")[:70])
    return p.summary()


if __name__ == "__main__":
    standalone(run)
