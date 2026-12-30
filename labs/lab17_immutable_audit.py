"""Lab 17 -- An immutable audit trail of agent actions (Object Lock / WORM).

Use case: a payment-dispute agent issues refunds. Regulators and auditors
need a record of every tool call that nobody, including the agent, an
attacker with its keys, or an admin in a hurry, can quietly edit or
delete. S3 Object Lock gives write-once-read-many retention per object
version; a hash chain makes any re-ordering or forgery detectable.

Proved against the server, not in Python: deletes of locked versions are
refused by MinIO itself. Governance mode can be bypassed by a privileged
caller on purpose; compliance mode can't be shortened by anyone.

Honest scope: the lab uses a separate bucket with Object Lock enabled at
creation (it can't be turned on later). Compliance records are locked
for two minutes only, so the bucket can be cleaned up afterwards. On
AIStor Free, version-specific deletes are a paid feature, so the
governance-bypass step reports a named skip there.
"""
import datetime as dt, hashlib, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import (BUCKET, Proof, error_code, get_json, is_moto, is_paid_tier_refusal, put_json,
                    standalone)

META = {
    "id": "17", "slug": "lab17", "title": "Immutable audit trail: Object Lock",
    "file": "labs/lab17_immutable_audit.py",
    "video": "Use-case lab (compliance)", "deck": "Deck Module 4 (versions and handoff)",
    "aistor": "AIStor and MinIO Object Lock (governance and compliance retention, legal hold), the same "
              "WORM controls used for SEC 17a-4 style records. Here: standard S3 Object Lock calls.",
    "concept": "Every agent action is written once, locked by the server, and chained by hash to the one "
               "before. Deleting or editing history is refused by storage, and any forgery breaks the chain.",
    "steps": [
        "Create an audit bucket with Object Lock and a default GOVERNANCE retention of one day.",
        "The agent appends one record per tool call; each record carries the hash of the previous one.",
        "Try to delete a locked record version: MinIO refuses it.",
        "Overwrite a record with a forged one: a new version appears, the original stays, the chain breaks.",
        "Verify by the pinned version IDs in the manifest: the true history still verifies.",
        "Put a legal hold on the case; lock one record in COMPLIANCE mode and try to shorten it.",
        "Show that GOVERNANCE can be bypassed on purpose by a privileged caller and COMPLIANCE can't.",
    ],
    "scope": "Retention is enforced by the server; the hash chain is computed in Python. Compliance "
             "retention here is two minutes so the lab bucket can be removed later. On AIStor Free the "
             "bypass delete is a paid feature and is skipped with a reason.",
    "say": "For an agent that moves money, I put its action log in a locked bucket: the storage refuses "
           "deletes, and a hash chain over pinned versions shows any attempt to rewrite history.",
    "break_it": [
        "Create the audit bucket without ObjectLockEnabledForBucket: the first check fails and deletes succeed.",
        "Verify the chain from the latest versions instead of the manifest: the forged record wins.",
    ],
    "customer": "When an auditor asks what your agent did on a case, you hand over a log that storage itself "
                "has kept immutable, with a chain that proves nothing was inserted or removed.",
}

ACTIONS = [
    {"tool": "read_evidence", "args": {"key": "cases/CASE-1042/gateway.log"}},
    {"tool": "search_memory", "args": {"query": "gateway-retry"}},
    {"tool": "decide", "args": {"verdict": "duplicate capture confirmed"}},
    {"tool": "issue_refund", "args": {"case": "CASE-1042", "amount_cents": 4999}},
]


def digest(record):
    return hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()


def append(s3, bucket, seq, action, prev_hash):
    record = {"seq": seq, "case": "CASE-1042", "agent": "investigator", **action, "prev": prev_hash}
    v = put_json(s3, f"audit/CASE-1042/{seq:04d}.json", record, bucket=bucket)
    return record, v


def verify(s3, bucket, entries):
    """Walk the chain. entries: [(key, version_or_None)]. Returns (ok, where_it_broke)."""
    prev = "genesis"
    for key, version in entries:
        rec = get_json(s3, key, bucket=bucket, version_id=version)
        if rec["prev"] != prev:
            return False, key
        prev = digest(rec)
    return True, None


def retention(s3, bucket, key, version):
    """The retention on one version; None where the backend can't say (moto)."""
    try:
        return s3.get_object_retention(Bucket=bucket, Key=key, VersionId=version)["Retention"]
    except Exception:
        if is_moto():
            return None
        raise


def refused(fn):
    try:
        fn()
        return False, "allowed"
    except Exception as e:                       # ClientError from the server
        msg = getattr(e, "response", {}).get("Error", {}).get("Message", "")
        return True, f"{error_code(e) or type(e).__name__}: {msg[:60]}"


def run(s3, bucket=BUCKET):
    p = Proof("Lab 17 immutable audit trail")
    audit = f"{bucket}-audit"[:63]
    p.step("an audit bucket with Object Lock")
    try:
        s3.head_bucket(Bucket=audit)
    except s3.exceptions.ClientError:
        s3.create_bucket(Bucket=audit, ObjectLockEnabledForBucket=True)
    s3.put_object_lock_configuration(Bucket=audit, ObjectLockConfiguration={
        "ObjectLockEnabled": "Enabled",
        "Rule": {"DefaultRetention": {"Mode": "GOVERNANCE", "Days": 1}}})
    cfg = s3.get_object_lock_configuration(Bucket=audit)["ObjectLockConfiguration"]
    p.check("the audit bucket has Object Lock with a default GOVERNANCE retention",
            cfg.get("ObjectLockEnabled") == "Enabled"
            and cfg["Rule"]["DefaultRetention"]["Mode"] == "GOVERNANCE")

    p.step("append-only, hash-chained records")
    prev, manifest = "genesis", []
    for i, action in enumerate(ACTIONS, 1):
        rec, v = append(s3, audit, i, action, prev)
        manifest.append((f"audit/CASE-1042/{i:04d}.json", v))
        prev = digest(rec)
    put_json(s3, "audit/CASE-1042/manifest.json",
             {"entries": [{"key": k, "version": v} for k, v in manifest], "head": prev}, bucket=audit)
    ret = retention(s3, audit, *manifest[0])
    if ret is None:
        p.skip("each record is locked automatically by the bucket's default retention",
               "moto can't read back default retention (HTTP 500); run on MinIO")
    else:
        p.check("each record is locked automatically by the bucket's default retention",
                ret["Mode"] == "GOVERNANCE", f"retain until {ret['RetainUntilDate']}")
    ok, _ = verify(s3, audit, manifest)
    p.check("the hash chain verifies over all records", ok, f"{len(manifest)} records")

    p.step("history can't be deleted or silently rewritten")
    key3, v3 = manifest[2]
    was_refused, code = refused(lambda: s3.delete_object(Bucket=audit, Key=key3, VersionId=v3))
    p.check("deleting a locked record version is refused by the server", was_refused, code)
    forged = get_json(s3, key3, bucket=audit, version_id=v3)
    forged["args"]["verdict"] = "no duplicate found"            # an attacker rewrites the decision
    put_json(s3, key3, forged, bucket=audit)
    ok_latest, broke = verify(s3, audit, [(k, None) for k, _ in manifest])
    p.check("a forged overwrite breaks the chain when you read latest versions",
            not ok_latest, f"chain breaks at {broke}, the record after the forgery")
    ok_pinned, _ = verify(s3, audit, manifest)
    p.check("verifying by the manifest's pinned versions still proves the true history", ok_pinned)
    p.check("the original record version is still there and still says what the agent decided",
            get_json(s3, key3, bucket=audit, version_id=v3)["args"]["verdict"] == "duplicate capture confirmed")

    p.step("legal hold and compliance retention")
    key4, v4 = manifest[3]
    s3.put_object_legal_hold(Bucket=audit, Key=key4, VersionId=v4, LegalHold={"Status": "ON"})
    p.check("the refund record carries a legal hold",
            s3.get_object_legal_hold(Bucket=audit, Key=key4, VersionId=v4)["LegalHold"]["Status"] == "ON")
    now = dt.datetime.now(dt.timezone.utc)
    kc = "audit/CASE-1042/0099.json"
    closing = {"seq": 99, "case": "CASE-1042", "agent": "investigator", "tool": "close_case",
               "args": {"case": "CASE-1042"}, "prev": prev}
    vc = s3.put_object(Bucket=audit, Key=kc, Body=json.dumps(closing, sort_keys=True).encode(),
                       ObjectLockMode="COMPLIANCE",
                       ObjectLockRetainUntilDate=now + dt.timedelta(minutes=2))["VersionId"]
    ret_c = retention(s3, audit, kc, vc)
    if ret_c is None:
        p.skip("a record can be written in COMPLIANCE mode with its own retention date",
               "moto can't read back retention (HTTP 500); run on MinIO")
    else:
        p.check("a record can be written in COMPLIANCE mode with its own retention date",
                ret_c["Mode"] == "COMPLIANCE")
    shorter, code = refused(lambda: s3.put_object_retention(
        Bucket=audit, Key=kc, VersionId=vc, BypassGovernanceRetention=True,
        Retention={"Mode": "COMPLIANCE", "RetainUntilDate": now + dt.timedelta(seconds=30)}))
    if is_moto() and not shorter:
        p.skip("COMPLIANCE retention can't be shortened, even with the governance bypass",
               "moto does not enforce compliance retention; run on MinIO")
    else:
        p.check("COMPLIANCE retention can't be shortened, even with the governance bypass", shorter, code)

    p.step("governance can be bypassed on purpose; compliance can't")
    if is_moto():
        p.skip("a privileged governance bypass deletes; compliance still refuses",
               "moto does not model the bypass header; run on MinIO")
        return p.summary()
    scratch, vs = append(s3, audit, 50, {"tool": "scratch", "args": {}}, "n/a")
    try:
        s3.delete_object(Bucket=audit, Key="audit/CASE-1042/0050.json", VersionId=vs,
                         BypassGovernanceRetention=True)
        bypass_ok = True
    except s3.exceptions.ClientError as e:
        if is_paid_tier_refusal(e):
            p.skip("a privileged governance bypass deletes; compliance still refuses",
                   "AIStor Free refuses version-specific deletes (XMinioPaidTierLicenseRequired)")
            return p.summary()
        bypass_ok = False
    comp_refused, code = refused(lambda: s3.delete_object(
        Bucket=audit, Key=kc, VersionId=vc, BypassGovernanceRetention=True))
    p.check("a privileged governance bypass deletes; compliance still refuses",
            bypass_ok and comp_refused, f"compliance delete: {code}")
    p.fact("audit_bucket", audit)
    return p.summary()


if __name__ == "__main__":
    standalone(run)
