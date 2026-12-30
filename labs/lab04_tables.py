"""Lab 04 -- Module 04: Tables for agents (the portable pattern).

Concepts: a findings table lets each run start from verified work; pin each
case to the snapshot that existed when it was decided; a reviewer diffs the
pinned snapshot against the current one (added AND changed rows); one writer
per namespace; a schema guard and column meaning in the tool description;
findings on retry are skipped, not duplicated; a writer that read an old
snapshot is refused instead of overwriting newer work.

Honest scope: the "table" here is a JSONL object plus a snapshot log of
object versions -- the portable pattern. AIStor Tables and Apache Iceberg do
this natively (snapshots, schema, catalog, atomic commits). Lab 04B runs the
same story on real Iceberg tables.
"""
import json, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import (BUCKET, Proof, ensure_bucket, exists, get_json, get_text, head,
                    put_json, put_text, standalone)

META = {
    "id": "04", "slug": "lab04", "title": "Tables for agents (portable pattern)",
    "file": "labs/lab04_tables.py",
    "video": "Course video 04", "deck": "Deck Module 4 (Tables)",
    "aistor": "AIStor Tables (built-in Iceberg REST catalog at /_iceberg). Here: JSONL plus a snapshot log "
              "of object versions. Lab 04B shows the real Iceberg version.",
    "concept": "A findings table lets each run start from verified work. Pin the snapshot at decision time; "
               "a reviewer compares pinned and current and asks whether new data changes the decision. One "
               "writer per namespace, a schema guard, and refusals that stop pointless retries.",
    "steps": [
        "The owner writes findings; every write appends to the snapshot log.",
        "Pin CASE-1042 to the snapshot that existed when it was decided.",
        "A later run adds CASE-1043 and changes CASE-1041 from open to confirmed.",
        "The reviewer diffs pinned against current: one row added, one row changed.",
        "A retry of the same run skips findings already written.",
        "A row with a bad verdict is refused, naming the allowed values.",
        "A non-owner write is refused with a next step; a stale writer is refused before it overwrites.",
    ],
    "scope": "The stale-writer check compares versions before writing, which is not atomic. Iceberg "
             "commits (Lab 04B) and S3 conditional writes give the atomic version; Lab 18 forces the race "
             "here and fixes it with If-Match.",
    "say": "Tables make agent decisions reconstructable: pin the snapshot at intake, and the reviewer can "
           "show exactly what changed since.",
    "break_it": [
        "Drop the snapshot pin and have the reviewer read 'latest': the diff now reports nothing changed.",
        "Remove the retry check in write_findings and run the retry step: the row count grows.",
    ],
    "customer": "When a regulator asks why an agent decided something last month, you can query the table "
                "as it stood that day, not as it stands now.",
}

OWNERS = {"investigator": "investigator-agent", "review": "reviewer-agent"}
COLUMNS = {"case", "verdict", "evidence_key", "run"}
VERDICTS = ("confirmed", "refuted", "open")
TOOL_DESCRIPTION = (
    "findings(case, verdict, evidence_key, run): verdict is one of "
    "confirmed|refuted|open; evidence_key points at the object version cited."
)


def table_key(ns):
    return f"lab04/tables/{ns}/findings.jsonl"


def read_findings(s3, ns, bucket=BUCKET, version_id=None):
    if version_id is None and not exists(s3, table_key(ns), bucket=bucket):
        return []
    text = get_text(s3, table_key(ns), bucket=bucket, version_id=version_id)
    return [json.loads(line) for line in text.splitlines() if line]


def current_snapshot(s3, ns, bucket=BUCKET):
    if not exists(s3, table_key(ns), bucket=bucket):
        return None
    return head(s3, table_key(ns), bucket=bucket)["VersionId"]


def validate(row):
    missing = COLUMNS - set(row)
    if missing:
        return f"missing columns: {', '.join(sorted(missing))}"
    if row["verdict"] not in VERDICTS:
        return f"verdict '{row['verdict']}' not allowed; use one of {', '.join(VERDICTS)}"
    return None


def write_findings(s3, ns, writer, rows, based_on, bucket=BUCKET):
    """Upsert rows by case. One writer per namespace; schema guard; retries
    are skipped; a writer whose snapshot is stale is refused."""
    owner = OWNERS.get(ns)
    if writer != owner:
        return {"ok": False, "refusal": f"namespace '{ns}' is owned by {owner}; '{writer}' may read "
                                        f"but not write. This will not change on retry. "
                                        f"Next step: hand your rows to {owner}."}
    for r in rows:
        err = validate(r)
        if err:
            return {"ok": False, "refusal": f"row for {r.get('case')}: {err}"}
    now = current_snapshot(s3, ns, bucket=bucket)
    if now != based_on:
        return {"ok": False, "refusal": "the table moved since you read it. "
                                        "Next step: re-read the current snapshot and redo the change."}
    table = {r["case"]: r for r in read_findings(s3, ns, bucket=bucket)}
    skipped = [r["case"] for r in rows if table.get(r["case"]) == r]
    changed = [r for r in rows if table.get(r["case"]) != r]
    if not changed:
        return {"ok": True, "version": now, "skipped": skipped, "written": 0}
    for r in changed:
        table[r["case"]] = r
    body = "\n".join(json.dumps(table[c], sort_keys=True) for c in sorted(table))
    version = put_text(s3, table_key(ns), body, bucket=bucket,
                       metadata={"writer": writer, "rows": len(table)})
    log_key = f"lab04/tables/{ns}/_snapshots.json"
    log = get_json(s3, log_key, bucket=bucket) if exists(s3, log_key, bucket=bucket) else []
    log.append({"snapshot": version, "parent": now, "writer": writer,
                "rows": len(table), "run": changed[0]["run"]})
    put_json(s3, log_key, log, bucket=bucket)
    return {"ok": True, "version": version, "skipped": skipped, "written": len(changed)}


def diff(pinned, now):
    a = {r["case"]: r for r in pinned}
    b = {r["case"]: r for r in now}
    return {"added": sorted(set(b) - set(a)), "removed": sorted(set(a) - set(b)),
            "changed": sorted(c for c in set(a) & set(b) if a[c] != b[c])}


def row(case, verdict, run):
    return {"case": case, "verdict": verdict, "run": run,
            "evidence_key": f"lab03/cases/{case}/evidence.md"}


def run(s3, bucket=BUCKET):
    p = Proof("Lab 04 tables")
    ensure_bucket(s3, bucket)
    ns = "investigator"

    p.step("owner writes; snapshot pinned at decision time")
    r1 = write_findings(s3, ns, "investigator-agent",
                        [row("CASE-1041", "open", "run-001"), row("CASE-1042", "confirmed", "run-001")],
                        based_on=current_snapshot(s3, ns, bucket=bucket), bucket=bucket)
    p.check("owner writes findings", r1["ok"] and r1["written"] == 2)
    put_json(s3, "lab04/cases/CASE-1042.json",
             {"case": "CASE-1042", "pinned_snapshot": r1["version"], "decided_at": "2026-12-21"},
             bucket=bucket)

    p.step("a later run moves the table on")
    r2 = write_findings(s3, ns, "investigator-agent",
                        [row("CASE-1041", "confirmed", "run-002"), row("CASE-1043", "open", "run-002")],
                        based_on=r1["version"], bucket=bucket)
    p.check("second run writes on top of the snapshot it read", r2["ok"] and r2["written"] == 2)

    p.step("reviewer: pinned versus current")
    case = get_json(s3, "lab04/cases/CASE-1042.json", bucket=bucket)
    pinned = read_findings(s3, ns, bucket=bucket, version_id=case["pinned_snapshot"])
    now = read_findings(s3, ns, bucket=bucket)
    d = diff(pinned, now)
    p.check("pinned snapshot reconstructs the decision-time table",
            len(pinned) == 2 and {r["case"] for r in pinned} == {"CASE-1041", "CASE-1042"})
    p.check("reviewer diff finds the added row", d["added"] == ["CASE-1043"], str(d))
    p.check("reviewer diff finds the changed row, not just new ones", d["changed"] == ["CASE-1041"])
    p.check("the decided case itself is unchanged, so its decision still applies",
            "CASE-1042" not in d["changed"])
    log = get_json(s3, f"lab04/tables/{ns}/_snapshots.json", bucket=bucket)
    p.check("snapshot log records each commit with its parent",
            [e["snapshot"] for e in log] == [r1["version"], r2["version"]] and
            log[1]["parent"] == r1["version"], f"{len(log)} snapshots")

    p.step("retries, schema guard, ownership, stale writers")
    r3 = write_findings(s3, ns, "investigator-agent",
                        [row("CASE-1041", "confirmed", "run-002"), row("CASE-1043", "open", "run-002")],
                        based_on=r2["version"], bucket=bucket)
    p.check("a retry skips findings already written",
            r3["ok"] and r3["written"] == 0 and len(read_findings(s3, ns, bucket=bucket)) == 3,
            f"skipped {r3['skipped']}")
    bad = write_findings(s3, ns, "investigator-agent", [row("CASE-1044", "probably", "run-003")],
                         based_on=r2["version"], bucket=bucket)
    p.check("schema guard names the allowed values", not bad["ok"] and "confirmed" in bad["refusal"],
            bad["refusal"])
    refused = write_findings(s3, ns, "reviewer-agent", [], based_on=r2["version"], bucket=bucket)
    p.check("non-owner write refused, says it will not change on retry",
            not refused["ok"] and "Next step" in refused["refusal"] and "retry" in refused["refusal"],
            refused["refusal"][:80] + "...")
    rv = write_findings(s3, "review", "reviewer-agent",
                        [row("CASE-1042", "confirmed", "review-001")],
                        based_on=current_snapshot(s3, "review", bucket=bucket), bucket=bucket)
    p.check("the reviewer writes its output in its own namespace", rv["ok"])
    stale = write_findings(s3, ns, "investigator-agent", [row("CASE-1045", "open", "run-004")],
                           based_on=r1["version"], bucket=bucket)
    p.check("a writer working from an old snapshot is refused, not allowed to overwrite",
            not stale["ok"] and "moved" in stale["refusal"])
    p.check("column meaning travels in the tool description", "verdict is one of" in TOOL_DESCRIPTION)
    print(f"  Tool description: {TOOL_DESCRIPTION}")
    return p.summary()


if __name__ == "__main__":
    standalone(run)
