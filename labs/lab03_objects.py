"""Lab 03 -- Module 03: Objects for agents.

Concepts proved with plain S3 versioning, metadata, tags and lifecycle:
- version-aware reads: replay the exact version an agent cited
- history as a tool: list versions; undo a delete; roll back by copying an old version
- metadata set at upload is a guardrail: HEAD answers without opening the file,
  and a size cap turns a whole-file read into a ranged read
- citation gate: a citation must resolve to a key AND a version that was read
- annotation pinned to a version (sidecar object naming the VersionId)
- manifest as trigger + queue directory: dedupe events by (key, version)
- thin checkpoints: progress plus versioned pointers, so any worker resumes
- transform-on-read in code (the deck's Object Lambda idea, done portably)
- tags and a lifecycle rule so scratch expires while evidence stays
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import (BUCKET, Proof, copy_version, ensure_bucket, get_json, get_text, head,
                    is_paid_tier_refusal,
                    list_keys, list_versions, put_json, put_text, standalone)

META = {
    "id": "03", "slug": "lab03", "title": "Objects for agents",
    "file": "labs/lab03_objects.py",
    "video": "Course video 03", "deck": "Deck Module 3 (Objects)",
    "aistor": "AIStor Objects: versioning, metadata, notifications with a queue directory, annotations, "
              "Object Lambda. Here: plain S3 versioning, HEAD, tags and lifecycle; Object Lambda is done in code.",
    "concept": "Versioning makes every agent read replayable and every change undoable. Metadata answers "
               "questions without opening files. A citation gate stops the model citing what it never read. "
               "Checkpoints stay thin: progress plus pointers to exact versions.",
    "steps": [
        "Write evidence v1, then v2; replay v1 exactly and list the history.",
        "Delete the evidence: the latest read fails, then removing the delete marker brings it back.",
        "Roll back by copying v1 over latest; v1, v2 and the rollback all stay in history.",
        "Read metadata with HEAD; a size cap refuses a whole-file read and offers a ranged read.",
        "Citation gate: a citation of an unread version fails; a read one passes.",
        "Pin an annotation to v1; deliver queue events twice and dedupe by key and version.",
        "Write a thin checkpoint with versioned pointers; a second worker resumes from it.",
        "Redact on read; tag evidence and set a lifecycle rule that expires scratch only.",
    ],
    "scope": "Transform-on-read runs in code; Object Lambda is the AIStor product version. The queue is "
             "objects in a prefix; AIStor's queue directory buffers real bucket notifications. Lifecycle is "
             "configured and read back, not waited out.",
    "say": "Versioning makes every agent read replayable and every change undoable, and a citation gate "
           "means the model can only cite a version it actually read.",
    "break_it": [
        "Turn versioning off in ensure_bucket and run again: the replay and rollback checks fail.",
        "Lower MAX_INLINE_BYTES to 10: even the small note now comes back as a ranged read.",
    ],
    "customer": "Agents make mistakes. With versioning, a bad overwrite or delete is a one-line undo, and "
                "every answer can point at the exact version it used.",
}

MAX_INLINE_BYTES = 200          # metadata guardrail: bigger files are read by range


def redact(text):
    return text.replace("4111-1111-1111-1111", "****-****-****-1111")


def read_tool(s3, key, bucket=BUCKET, read_log=None):
    """A read tool that checks size before opening and logs (key, version)."""
    h = head(s3, key, bucket=bucket)
    size, ver = h["ContentLength"], h.get("VersionId")
    if size > MAX_INLINE_BYTES:
        part = get_text(s3, key, bucket=bucket, version_id=ver,
                        byte_range=(0, MAX_INLINE_BYTES - 1))
        result = {"ok": True, "partial": True, "text": part, "version": ver,
                  "note": f"{size} bytes; showing the first {MAX_INLINE_BYTES}. "
                          f"Ask for a range to read more."}
    else:
        result = {"ok": True, "partial": False, "version": ver,
                  "text": get_text(s3, key, bucket=bucket, version_id=ver)}
    if read_log is not None:
        read_log.add((key, ver))
    return result


def citation_gate(citation, read_log):
    """Fail the tool call before the model can cite something it never read."""
    if (citation["key"], citation["version"]) not in read_log:
        return {"ok": False, "refusal": f"no read of {citation['key']} at version "
                                        f"{str(citation['version'])[:8]} this run. Read it first."}
    return {"ok": True}


def run(s3, bucket=BUCKET):
    p = Proof("Lab 03 objects")
    ensure_bucket(s3, bucket)
    key = "lab03/cases/CASE-1042/evidence.md"

    p.step("versions: replay what was cited")
    v1 = put_text(s3, key, "Card 4111-1111-1111-1111 charged twice.",
                  bucket=bucket, metadata={"case": "CASE-1042", "kind": "evidence"})
    v2 = put_text(s3, key, "Card 4111-1111-1111-1111 charged twice; gateway retry confirmed.",
                  bucket=bucket, metadata={"case": "CASE-1042", "kind": "evidence"})
    p.check("overwrite creates a new version", v1 and v2 and v1 != v2,
            f"v1={str(v1)[:8]} v2={str(v2)[:8]}")
    p.check("exact cited version replays",
            "gateway retry" not in get_text(s3, key, bucket=bucket, version_id=v1))
    p.check("latest read sees the update", "gateway retry" in get_text(s3, key, bucket=bucket))
    hist = list_versions(s3, key, bucket=bucket)
    p.check("history lists both versions, newest first",
            [h["version"] for h in hist] == [v2, v1], f"{len(hist)} versions")

    p.step("history as a tool: undo a delete, roll back an edit")
    s3.delete_object(Bucket=bucket, Key=key)                 # creates a delete marker
    try:
        get_text(s3, key, bucket=bucket)
        deleted = False
    except s3.exceptions.ClientError:
        deleted = True
    marker = [h for h in list_versions(s3, key, bucket=bucket) if h["delete_marker"]]
    p.check("a delete only hides the object behind a delete marker",
            deleted and len(marker) == 1)
    try:
        s3.delete_object(Bucket=bucket, Key=key, VersionId=marker[0]["version"])
        p.check("removing the delete marker undoes the delete",
                "gateway retry" in get_text(s3, key, bucket=bucket))
    except s3.exceptions.ClientError as e:
        if not is_paid_tier_refusal(e):
            raise
        # AIStor Free refuses version-specific deletes (HTTP 405). The portable
        # undo is to copy the last real version back over the marker.
        p.skip("removing the delete marker undoes the delete",
               "AIStor Free refuses version-specific deletes (XMinioPaidTierLicenseRequired)")
        copy_version(s3, key, v2, bucket=bucket)
        p.check("on AIStor Free, copying the last version back undoes the delete",
                "gateway retry" in get_text(s3, key, bucket=bucket))
    v3 = copy_version(s3, key, v1, bucket=bucket,
                      metadata={"case": "CASE-1042", "kind": "evidence", "rollback-of": v2})
    p.check("rollback copies v1 over latest as a new version",
            get_text(s3, key, bucket=bucket) == get_text(s3, key, bucket=bucket, version_id=v1)
            and v3 not in (v1, v2))
    p.check("nothing was lost: v1, v2 and the rollback are all in history",
            {v1, v2, v3} <= {h["version"] for h in list_versions(s3, key, bucket=bucket)})
    put_text(s3, key, "Card 4111-1111-1111-1111 charged twice; gateway retry confirmed.",
             bucket=bucket, metadata={"case": "CASE-1042", "kind": "evidence"})

    p.step("metadata as a guardrail")
    meta = head(s3, key, bucket=bucket)["Metadata"]
    p.check("metadata routes the tool without opening the file",
            meta.get("kind") == "evidence", f"metadata={meta}")
    big_key = "lab03/cases/CASE-1042/gateway-log.txt"
    put_text(s3, big_key, "\n".join(f"2026-12-20T10:{i:02d}:00Z capture attempt {i}"
                                    for i in range(40)), bucket=bucket, metadata={"kind": "log"})
    reads = set()
    big = read_tool(s3, big_key, bucket=bucket, read_log=reads)
    small = read_tool(s3, key, bucket=bucket, read_log=reads)
    p.check("a file over the size cap comes back as a ranged read with a note",
            big["partial"] and len(big["text"]) == MAX_INLINE_BYTES, big["note"])
    p.check("a small file comes back whole", not small["partial"])

    p.step("citation gate")
    good = citation_gate({"key": key, "version": small["version"]}, reads)
    bad = citation_gate({"key": key, "version": v1}, reads)
    p.check("citing a version that was read passes", good["ok"])
    p.check("citing a version never read this run fails before the model can cite it",
            not bad["ok"], bad.get("refusal", "")[:70])

    p.step("annotations, queue, checkpoint")
    put_json(s3, "lab03/annotations/CASE-1042.json",
             {"annotates_key": key, "annotates_version": v1,
              "note": "This version is what the investigator cited."}, bucket=bucket)
    ann = get_json(s3, "lab03/annotations/CASE-1042.json", bucket=bucket)
    p.check("annotation stays pinned to the cited version", ann["annotates_version"] == v1)

    events = [{"key": key, "version": v1}, {"key": key, "version": v1},
              {"key": key, "version": v2}, {"key": big_key, "version": v1}]
    for i, e in enumerate(events):
        put_json(s3, f"lab03/queue/event-{i}.json", e, bucket=bucket)
    seen, processed = set(), 0
    for k in sorted(list_keys(s3, "lab03/queue/", bucket=bucket)):
        e = get_json(s3, k, bucket=bucket)
        ident = (e["key"], e["version"])           # dedupe on key AND version
        if ident in seen:
            continue                               # duplicate delivery, skipped
        seen.add(ident)
        processed += 1
    p.check("queue dedupes by key and version", processed == 3,
            f"{len(events)} events -> {processed} processed")

    put_json(s3, "lab03/checkpoints/run-001.json",
             {"step": 2, "done": ["read evidence", "check gateway log"], "next": "issue refund",
              "pointers": [{"key": key, "version": v2}, {"key": big_key, "version": big["version"]}]},
             bucket=bucket)
    ck_body = get_text(s3, "lab03/checkpoints/run-001.json", bucket=bucket)
    resumed = get_json(s3, "lab03/checkpoints/run-001.json", bucket=bucket)
    p.check("any worker resumes from the checkpoint",
            resumed["next"] == "issue refund" and resumed["step"] == 2)
    p.check("the checkpoint is thin: pointers, not documents",
            "capture attempt" not in ck_body and len(ck_body) < 600, f"{len(ck_body)} bytes")
    p.check("a resumed worker reads exactly the pinned evidence version",
            "gateway retry" in get_text(s3, resumed["pointers"][0]["key"], bucket=bucket,
                                        version_id=resumed["pointers"][0]["version"]))

    p.step("transform-on-read, tags and lifecycle")
    agent_view = redact(get_text(s3, key, bucket=bucket))
    p.check("agent view is redacted", "4111-1111" not in agent_view)
    p.check("original stays intact", "4111-1111-1111-1111" in get_text(s3, key, bucket=bucket))
    s3.put_object_tagging(Bucket=bucket, Key=key,
                          Tagging={"TagSet": [{"Key": "retention", "Value": "case-evidence"}]})
    tags = {t["Key"]: t["Value"] for t in s3.get_object_tagging(Bucket=bucket, Key=key)["TagSet"]}
    p.check("evidence carries a retention tag", tags.get("retention") == "case-evidence")
    s3.put_bucket_lifecycle_configuration(Bucket=bucket, LifecycleConfiguration={"Rules": [
        {"ID": "expire-scratch", "Status": "Enabled", "Filter": {"Prefix": "lab03/scratch/"},
         "Expiration": {"Days": 7}},
        {"ID": "trim-old-versions", "Status": "Enabled", "Filter": {"Prefix": "lab03/queue/"},
         "NoncurrentVersionExpiration": {"NoncurrentDays": 30}},
    ]})
    rules = s3.get_bucket_lifecycle_configuration(Bucket=bucket)["Rules"]
    p.check("lifecycle expires scratch and old queue versions, never evidence",
            {r["ID"] for r in rules} >= {"expire-scratch", "trim-old-versions"} and
            all("cases/" not in str(r.get("Filter")) for r in rules), f"{len(rules)} rules")
    return p.summary()


if __name__ == "__main__":
    standalone(run)
