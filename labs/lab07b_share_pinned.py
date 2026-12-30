"""Lab 07B -- Course videos 07-08 and 04: share a pinned version outside the agent.

Concept: a reviewer, auditor or another platform sometimes needs to read
the exact evidence an agent cited without getting keys to the bucket. A
presigned URL names one key at one version, expires, and can't be edited:
change the version in the URL and the signature no longer matches. Later
overwrites don't change what the link returns.

Honest scope: presigned URLs are the portable, object-level pattern. AIStor
OpenSharing is the product feature for tables (Delta Sharing protocol:
read-only, one token per consumer, pinned by snapshot, readable from
platforms such as Databricks). It is not used or claimed here.
"""
import sys, os, time, urllib.error, urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import BUCKET, Proof, ensure_bucket, put_text, standalone

META = {
    "id": "07B", "slug": "lab07b", "title": "Share a pinned version",
    "file": "labs/lab07b_share_pinned.py",
    "video": "Course videos 07-08 and 04", "deck": "Deck Modules 4 and 6 (OpenSharing, handoff)",
    "aistor": "AIStor OpenSharing for tables (Delta Sharing). Here: S3 presigned URLs for one object "
              "version, the portable equivalent for documents.",
    "concept": "Give an outside reader one exact version, read-only, for a limited time, with no keys. The "
               "link survives later overwrites and breaks if anyone edits it.",
    "steps": [
        "Write evidence v1, presign a GET for v1 that expires in 5 minutes, then overwrite with v2.",
        "Fetch the link with plain HTTP and no credentials: it returns v1, not v2.",
        "Edit the link to point at v2: the server refuses it (signature mismatch).",
        "Fetch the bare object URL without a signature: refused.",
        "Presign with a 1-second expiry and wait: the expired link is refused.",
    ],
    "scope": "Links are SigV4 (v3 fix: v2 signed SigV2, so its tamper checks never really ran). One object per link. For a table snapshot shared with another platform, AIStor's "
             "OpenSharing is the product answer. moto does not check signatures, so the edited-link and expiry "
             "checks are reported as skipped there and only run against MinIO.",
    "say": "For outside reviewers I hand over a signed, expiring link to the exact version the agent "
           "cited; no keys change hands and the link can't be pointed anywhere else.",
    "break_it": [
        "Drop VersionId from the presign Params: the link now follows 'latest' and returns v2.",
        "Raise ExpiresIn on the short link and re-run: the expiry check fails.",
    ],
    "customer": "Auditors get exactly the evidence the agent used, read-only and time-limited, without "
                "an account on your storage.",
}


def fetch(url):
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")


def run(s3, bucket=BUCKET):
    p = Proof("Lab 07B share a pinned version")
    ensure_bucket(s3, bucket)
    key = "lab07b/cases/CASE-1042/evidence.md"

    v1 = put_text(s3, key, "One authorization, two captures (v1, cited).", bucket=bucket)
    url = s3.generate_presigned_url("get_object", ExpiresIn=300,
                                    Params={"Bucket": bucket, "Key": key, "VersionId": v1})
    put_text(s3, key, "Edited later (v2).", bucket=bucket)

    p.check("the link is signed with SigV4, not the legacy SigV2 scheme",
            "X-Amz-Algorithm=AWS4-HMAC-SHA256" in url and "X-Amz-Expires=300" in url,
            "v3 fix: v2 links were SigV2, so the tamper checks below never ran")
    status, body = fetch(url)
    p.check("the link returns the pinned version, with no credentials", status == 200 and "v1" in body,
            f"HTTP {status}")
    p.check("a later overwrite does not change what the link returns", "v2" not in body)

    latest = s3.head_object(Bucket=bucket, Key=key)["VersionId"]
    parts = urllib.parse.urlsplit(url)
    q = urllib.parse.parse_qsl(parts.query)
    edited = urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(
        [(k, latest if k == "versionId" else v) for k, v in q])))
    bare = urllib.parse.urlunsplit(parts._replace(query=""))
    short = s3.generate_presigned_url("get_object", ExpiresIn=1,
                                      Params={"Bucket": bucket, "Key": key, "VersionId": v1})
    status_b, _ = fetch(bare)
    p.check("the object is not readable without a signature", status_b in (401, 403), f"HTTP {status_b}")
    probe, _ = fetch(url.replace("X-Amz-Signature=", "X-Amz-Signature=00"))
    p.fact("tampered_signature_http_status", probe)
    if probe == 200:
        # moto's S3 server does not verify signatures unless its auth mode is on,
        # so signature and expiry checks can only be shown against MinIO.
        why = "moto does not check signatures; run against MinIO to see this refused"
        p.skip("editing the version in the link breaks the signature", why)
        p.skip("an expired link is refused", why)
        return p.summary()
    status_e, _ = fetch(edited)
    p.check("editing the version in the link breaks the signature", status_e == 403, f"HTTP {status_e}")
    time.sleep(2.5)
    status_x, _ = fetch(short)
    p.check("an expired link is refused", status_x == 403, f"HTTP {status_x}")
    return p.summary()


if __name__ == "__main__":
    standalone(run)
