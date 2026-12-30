"""Lab 10 -- Course videos 09-10 continued: evidence, clock, repeats, routing.

Concepts: evidence by pointer -- code resolves every id the model cites;
the tool takes doc_id only and reads as_of from harness state, so every
stage sees the same moment; point-in-time reads pick the object version
that was current at the harness clock; "no such document" rather than
anything that hints unavailable data exists; a repeat guard with
normalised arguments refuses re-reads of data nobody writes mid-run; the
final answer passes a citation gate; paths pick the area and the area
decides whether a write is allowed.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import (BUCKET, Proof, ensure_bucket, get_json, get_text, head, list_versions,
                    put_json, put_text, standalone)

META = {
    "id": "10", "slug": "lab10", "title": "Tools: evidence, clock, repeats, routing",
    "file": "labs/lab10_tools_evidence.py",
    "video": "Course videos 09-10", "deck": "Deck Module 7 (Tools)",
    "aistor": "Object versions for point-in-time reads; on AIStor Tables the same idea is a pinned "
              "snapshot ID. The tool design itself is product-neutral.",
    "concept": "The model cites ids; code resolves them at the harness clock. The read tool's interface is "
               "narrow on purpose. Repeats are refused with a hint to finish. Paths decide the area, and the "
               "area decides the operation.",
    "steps": [
        "Resolve ev-1 by pointer; ev-2, recorded after the harness clock, is 'not found as of' the clock.",
        "read_document takes doc_id only; it reads the version current at the clock, not the latest.",
        "Repeat the same read with different spacing and case: the guard refuses it and says to finish.",
        "An invented id gives 'no such document'.",
        "The final answer passes the citation gate only if every cited id was resolved this run.",
        "Route paths: workspace and shared writable, library read-only, anything else refused.",
    ],
    "scope": "Point-in-time uses a recorded-at stamp on each version, because LastModified is set by the "
             "server and can't be back-dated in a lab.",
    "say": "The model cites ids; code resolves them at one harness clock, so every stage of a run sees the "
           "same moment.",
    "break_it": [
        "Let read_document accept as_of from the model and pass a future time: it now sees the later version.",
        "Remove _normalise in the repeat guard: the reworded repeat slips through.",
    ],
    "customer": "Every fact in an agent's answer links to a record that existed at the time of the "
                "decision, and invented citations can't get through.",
}

BASE = "lab10"
EVIDENCE = {
    "ev-1": {"case": "CASE-1042", "fact": "one authorization, two captures",
             "recorded_at": "2026-12-20T10:00:00Z"},
    "ev-2": {"case": "CASE-1042", "fact": "refund issued", "recorded_at": "2026-12-22T10:00:00Z"},
}


def _normalise(**kw):
    return tuple(sorted((k, " ".join(str(v).lower().split())) for k, v in kw.items()))


class EvidenceTools:
    def __init__(self, s3, harness_state, bucket=BUCKET):
        self.s3, self.bucket = s3, bucket
        self.clock = harness_state["as_of"]          # set by the harness, never the model
        self.resolved, self.seen = set(), set()

    def _guard(self, name, **kw):
        sig = (name,) + _normalise(**kw)
        if sig in self.seen:
            return {"ok": False, "refusal": "this exact call was already made and its result is in the "
                                            "conversation. Next step: return your final result."}
        self.seen.add(sig)
        return None

    def resolve(self, evidence_id):
        """Code resolves the pointer; records after the clock answer not found."""
        g = self._guard("resolve", evidence_id=evidence_id)
        if g:
            return g
        eid = " ".join(evidence_id.lower().split())
        try:
            rec = get_json(self.s3, f"{BASE}/evidence/{eid}.json", bucket=self.bucket)
        except self.s3.exceptions.ClientError:
            return {"ok": False, "refusal": f"no such evidence: {eid}"}
        if rec["recorded_at"] > self.clock:
            return {"ok": False, "refusal": f"{eid}: not found as of {self.clock}"}
        self.resolved.add(eid)
        return {"ok": True, "evidence": rec}

    def read_document(self, doc_id):
        """Narrow interface: doc_id only. The version is chosen by the clock."""
        g = self._guard("read_document", doc_id=doc_id)
        if g:
            return g
        key = f"{BASE}/library/{doc_id}.md"
        try:
            versions = [v for v in list_versions(self.s3, key, bucket=self.bucket) if not v["delete_marker"]]
        except self.s3.exceptions.ClientError:
            versions = []
        for v in versions:                                   # newest first
            m = head(self.s3, key, bucket=self.bucket, version_id=v["version"])["Metadata"]
            if m.get("recorded-at", "") <= self.clock:
                self.resolved.add(doc_id)
                return {"ok": True, "version": v["version"],
                        "text": get_text(self.s3, key, bucket=self.bucket, version_id=v["version"])}
        return {"ok": False, "refusal": f"no such document: {doc_id}"}


def citation_gate(answer, tools):
    missing = [c for c in answer["cites"] if c not in tools.resolved]
    if missing:
        return {"ok": False, "refusal": f"cited but never resolved this run: {', '.join(missing)}"}
    return {"ok": True}


def route_file(path, op="read"):
    """The path picks the area; the area decides the operation."""
    areas = {"workspace/": True, "shared/": True, "library/": False}
    for prefix, writable in areas.items():
        if path.startswith(prefix):
            if op == "write" and not writable:
                return {"ok": False, "area": prefix[:-1], "refusal": f"{prefix} is read-only; write to "
                                                                     "workspace/ or shared/."}
            return {"ok": True, "area": prefix[:-1], "writable": writable}
    return {"ok": False, "area": None, "refusal": "path must start with workspace/, shared/ or library/"}


def run(s3, bucket=BUCKET):
    p = Proof("Lab 10 evidence, clock, routing")
    ensure_bucket(s3, bucket)
    for eid, rec in EVIDENCE.items():
        put_json(s3, f"{BASE}/evidence/{eid}.json", rec, bucket=bucket)
    put_text(s3, f"{BASE}/library/refund-policy.md", "Refund window: 120 days.", bucket=bucket,
             metadata={"recorded-at": "2026-11-01T00:00:00Z"})
    put_text(s3, f"{BASE}/library/refund-policy.md", "Refund window: 60 days.", bucket=bucket,
             metadata={"recorded-at": "2026-12-23T00:00:00Z"})
    put_json(s3, f"{BASE}/runs/run-001/state.json", {"case": "CASE-1042", "as_of": "2026-12-21T00:00:00Z"},
             bucket=bucket)
    tools = EvidenceTools(s3, get_json(s3, f"{BASE}/runs/run-001/state.json", bucket=bucket), bucket=bucket)

    p.step("pointers resolved at the harness clock")
    r1 = tools.resolve("ev-1")
    p.check("cited evidence resolves by pointer", r1["ok"] and "two captures" in r1["evidence"]["fact"])
    r2 = tools.resolve("ev-2")
    p.check("a later record answers not found at the harness clock",
            not r2["ok"] and "not found as of" in r2["refusal"], r2["refusal"])
    doc = tools.read_document("refund-policy")
    p.check("read_document picks the version current at the clock, not the latest",
            doc["ok"] and "120 days" in doc["text"], doc.get("text"))
    p.check("the tool takes doc_id only; the time comes from harness state",
            tools.read_document.__code__.co_varnames[:2] == ("self", "doc_id"))

    p.step("repeat guard")
    r3 = tools.resolve("  EV-1 ")
    p.check("a reworded repeat of the same read is refused and says to finish",
            not r3["ok"] and "final result" in r3["refusal"])
    r4 = tools.resolve("ev-999")
    p.check("an invented id says no such evidence", not r4["ok"] and "no such" in r4["refusal"])
    p.check("a missing document says no such document, nothing more",
            tools.read_document("chargeback-policy")["refusal"] == "no such document: chargeback-policy")

    p.step("citation gate on the final answer")
    good = citation_gate({"text": "Refund the duplicate.", "cites": ["ev-1", "refund-policy"]}, tools)
    bad = citation_gate({"text": "Refund already issued.", "cites": ["ev-1", "ev-2"]}, tools)
    p.check("an answer citing only resolved ids passes", good["ok"])
    p.check("an answer citing an id never resolved is rejected", not bad["ok"], bad.get("refusal"))

    p.step("paths select the route")
    p.check("workspace path routes writable", route_file("workspace/draft.md", "write")["ok"])
    p.check("library is read-only: a write there fails with where to write instead",
            not route_file("library/refund-policy.md", "write")["ok"])
    p.check("unknown path refused", not route_file("etc/passwd")["ok"])
    return p.summary()


if __name__ == "__main__":
    standalone(run)
