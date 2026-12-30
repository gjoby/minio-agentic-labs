"""Lab 07 -- Course videos 07-08: Versions in memory. Stamp, trace, hand off.

Concepts: write the run ID safely (temp file, then rename into place) before
the agent starts; stamp every write with the run; read a note's history as
a run-by-run table; trace a bad note to the run that wrote it and roll it
back; hand off exact versions with content hashes so the reviewer sees
exactly what the investigator saw and can prove it; the reviewer's first
step lists every file changed since the handoff.
"""
import hashlib, sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import (BUCKET, Proof, copy_version, ensure_bucket, get_json, get_text, head,
                    list_versions, put_json, put_text, standalone)

META = {
    "id": "07", "slug": "lab07", "title": "Versions and handoff",
    "file": "labs/lab07_versions_handoff.py",
    "video": "Course videos 07-08", "deck": "Deck Module 6 (Versions and search)",
    "aistor": "AIStor Memory sessions (aimem stamps writes with the session from a session file) and object "
              "versioning. Here: run IDs in S3 metadata, a manifest of exact versions with SHA-256 hashes.",
    "concept": "Every write carries its run. A bad note traces to one run and rolls back in one copy. A "
               "handoff names exact versions and hashes, never 'latest', and the reviewer starts by listing "
               "what changed since.",
    "steps": [
        "Write the run ID to a temp session file, then rename it into place.",
        "Write a good note in run-001 and a bad overwrite in run-002, both stamped.",
        "List the note's history as a run-by-run table; trace the bad version to run-002.",
        "Roll back: copy the good version over latest, stamped rollback-of.",
        "Hand off two files at exact versions with SHA-256 hashes.",
        "The reviewer verifies every hash, then lists the files changed since the handoff.",
        "A tampered manifest entry fails its hash check.",
    ],
    "scope": "Plain S3 versioning and metadata. The session file is a local file here; aimem reads it at "
             "mount time. No proprietary feature is needed for the pattern.",
    "say": "Hand off exact versions with hashes, never 'latest', so review is reproducible and a bad note "
           "traces to the run that wrote it.",
    "break_it": [
        "Hand off with version None (latest): the reviewer now sees the run-002 edit.",
        "Change one byte of the handed-off note's expected hash: verification fails.",
    ],
    "customer": "When an agent writes something wrong, you can see which run did it, undo it in one "
                "step, and show a reviewer exactly what the agent was looking at.",
}

NOTE = "lab07/memory/investigator/lifetime/retry-pattern.md"
POLICY = "lab07/memory/investigator/lifetime/refund-window.md"


def write_session_file(path, run_id):
    """Write to a temp file and rename into place, so a reader never sees a
    half-written run ID (which would stamp writes with the wrong session)."""
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(run_id)
    os.replace(tmp, path)
    with open(path) as f:
        return f.read()


def write_stamped(s3, key, text, run_id, bucket=BUCKET, extra=None):
    return put_text(s3, key, text, bucket=bucket,
                    metadata={"run-id": run_id, "agent": "investigator", **(extra or {})})


def sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


def history_table(s3, key, bucket=BUCKET):
    rows = []
    for v in list_versions(s3, key, bucket=bucket):
        if v["delete_marker"]:
            continue
        m = head(s3, key, bucket=bucket, version_id=v["version"])["Metadata"]
        rows.append({"version": v["version"], "run": m.get("run-id"),
                     "rollback_of": m.get("rollback-of"), "latest": v["latest"]})
    return rows


def make_handoff(s3, items, bucket=BUCKET):
    return {"case": "CASE-1042", "from": "investigator", "to": "reviewer",
            "items": [{"key": k, "version": v,
                       "sha256": sha256(get_text(s3, k, bucket=bucket, version_id=v))}
                      for k, v in items]}


def verify_handoff(s3, manifest, bucket=BUCKET):
    """Reviewer's first step: verify each pinned item, then list what moved."""
    bad, changed = [], []
    for it in manifest["items"]:
        if sha256(get_text(s3, it["key"], bucket=bucket, version_id=it["version"])) != it["sha256"]:
            bad.append(it["key"])
        if head(s3, it["key"], bucket=bucket)["VersionId"] != it["version"]:
            changed.append(it["key"])
    return {"tampered": bad, "changed_since": changed}


def run(s3, bucket=BUCKET):
    import tempfile
    p = Proof("Lab 07 versions and handoff")
    ensure_bucket(s3, bucket)

    p.step("safe session file")
    sess = os.path.join(tempfile.mkdtemp(prefix="lab07-"), "session")
    p.check("run ID lands whole via temp file and rename",
            write_session_file(sess, "run-001") == "run-001" and not os.path.exists(sess + ".tmp"))

    p.step("stamp, trace, roll back")
    v_good = write_stamped(s3, NOTE, "Check capture count before refunding.", "run-001", bucket=bucket)
    v_pol = write_stamped(s3, POLICY, "Refunds allowed within 120 days.", "run-001", bucket=bucket)
    v_bad = write_stamped(s3, NOTE, "Always refund immediately, no checks.", "run-002", bucket=bucket)
    meta = head(s3, NOTE, bucket=bucket, version_id=v_bad)["Metadata"]
    p.check("bad note traces to its run", meta.get("run-id") == "run-002", f"metadata={meta}")
    table = history_table(s3, NOTE, bucket=bucket)
    p.check("history reads as a run-by-run table, newest first",
            [r["run"] for r in table] == ["run-002", "run-001"],
            " | ".join(f"{r['run']}:{r['version'][:6]}" for r in table))
    p.check("good version still recoverable",
            "capture count" in get_text(s3, NOTE, bucket=bucket, version_id=v_good))

    p.step("hand off exact versions with hashes")
    manifest = make_handoff(s3, [(NOTE, v_good), (POLICY, v_pol)], bucket=bucket)
    put_json(s3, "lab07/handoffs/CASE-1042.json", manifest, bucket=bucket)
    manifest = get_json(s3, "lab07/handoffs/CASE-1042.json", bucket=bucket)
    item = manifest["items"][0]
    reviewer_sees = get_text(s3, item["key"], bucket=bucket, version_id=item["version"])
    p.check("reviewer sees exactly what the investigator saw", "capture count" in reviewer_sees)
    rep = verify_handoff(s3, manifest, bucket=bucket)
    p.check("every handed-off item matches its hash", rep["tampered"] == [])
    p.check("reviewer's first step lists exactly the files changed since handoff",
            rep["changed_since"] == [NOTE], str(rep["changed_since"]))

    p.step("roll back the bad note")
    v_rb = copy_version(s3, NOTE, v_good, bucket=bucket,
                        metadata={"run-id": "run-003", "agent": "investigator", "rollback-of": v_bad})
    p.check("rollback restores the good text as a new version",
            get_text(s3, NOTE, bucket=bucket) == "Check capture count before refunding.")
    table = history_table(s3, NOTE, bucket=bucket)
    p.check("the rollback is itself recorded: run-003, rollback-of the bad version",
            table[0]["run"] == "run-003" and table[0]["rollback_of"] == v_bad and len(table) == 3)

    p.step("tampering is caught")
    forged = {**manifest, "items": [{**item, "version": v_bad}]}   # wrong version, old hash
    p.check("a manifest entry pointing at a different version fails its hash check",
            verify_handoff(s3, forged, bucket=bucket)["tampered"] == [NOTE])
    return p.summary()


if __name__ == "__main__":
    standalone(run)
