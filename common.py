"""Shared helpers for the MinIO agentic labs.

Honest scope: these labs run against community MinIO (or any S3-compatible
store) through boto3. They prove the *patterns* from the AIStor agentic
course (objects, tables, memory, versions, tools, prompts) with plain S3
APIs. They do not use or claim AIStor proprietary features (AIStor Memory
mounts and vault, the AIStor Tables built-in Iceberg catalog, Object
Lambda, OpenSharing). Where the course names a product feature, the lab
shows the portable pattern in code and says so in its META["aistor"] line.

Every lab module exposes:
  META  -- what the lab proves, which course video and deck module it maps
           to, the AIStor feature it stands in for, and the interview line
  run(s3, bucket=...) -> {"lab", "passed", "total", ...}
"""
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.request

import boto3
from botocore.config import Config

BUCKET = os.environ.get("LAB_BUCKET", "agent-labs")
DEFAULT_ENDPOINT = "http://127.0.0.1:9000"


# --------------------------------------------------------------------------
# Connection
# --------------------------------------------------------------------------
def endpoint():
    return os.environ.get("MINIO_ENDPOINT", DEFAULT_ENDPOINT)


def credentials():
    """Local-dev defaults are the public community MinIO defaults.
    Anywhere real, set MINIO_ACCESS_KEY / MINIO_SECRET_KEY from .env."""
    return (os.environ.get("MINIO_ACCESS_KEY", "minioadmin"),
            os.environ.get("MINIO_SECRET_KEY", "minioadmin"))


def _config(retries=3, service="s3"):
    # signature_version="s3v4" matters: without it boto3 signs presigned URLs
    # with the legacy SigV2 scheme (AWSAccessKeyId/Signature), and the v2 labs'
    # tamper and expiry checks never touched the real signature (v3 fix).
    if service != "s3":                          # STS and others sign with plain SigV4
        return Config(retries={"max_attempts": retries, "mode": "standard"},
                      connect_timeout=5, read_timeout=30)
    return Config(s3={"addressing_style": "path"}, signature_version="s3v4",
                  retries={"max_attempts": retries, "mode": "standard"},
                  connect_timeout=5, read_timeout=30)


def client_from_env(retries=3, access_key=None, secret_key=None, session_token=None,
                    service="s3"):
    """boto3 client pointed at MinIO. Path-style addressing is required
    for MinIO on a bare host:port. A small retry budget keeps a lab from
    hanging forever when the server is down (Lab 09 shows why). Pass
    temporary credentials (Lab 19) to act as one agent instead of root."""
    ak, sk = credentials()
    return boto3.client(
        service,
        endpoint_url=endpoint(),
        aws_access_key_id=access_key or ak,
        aws_secret_access_key=secret_key or sk,
        aws_session_token=session_token,
        region_name=os.environ.get("MINIO_REGION", "us-east-1"),
        config=_config(retries, service),
    )


# --------------------------------------------------------------------------
# Backends and paid-tier features
# --------------------------------------------------------------------------
PAID_TIER_CODES = {"XMinioPaidTierLicenseRequired"}


def error_code(exc):
    return getattr(exc, "response", {}).get("Error", {}).get("Code", "")


def is_paid_tier_refusal(exc):
    """AIStor Free answers some calls (version-specific delete, SSE, replication)
    with HTTP 405 XMinioPaidTierLicenseRequired. Labs report that as a named skip,
    never as a silent pass or a crash."""
    return error_code(exc) in PAID_TIER_CODES


def is_moto():
    return backend_name() == "moto"


def wait_for_endpoint(url=None, timeout=30):
    """Wait until something answers HTTP at the endpoint. MinIO answers
    /minio/health/live with 200; any HTTP answer means the port is up."""
    url = (url or endpoint()).rstrip("/") + "/minio/health/live"
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            urllib.request.urlopen(url, timeout=3)
            return True
        except urllib.error.HTTPError:
            return True                      # answered, just not 200
        except Exception as e:               # refused, DNS, timeout
            last = e
            time.sleep(1)
    raise SystemExit(f"No S3 endpoint answering at {url} after {timeout}s "
                     f"({last}). Start MinIO (docker compose up -d) or use --moto.")


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_moto_server():
    """Start moto's S3 server on a free loopback port and point the labs at
    it. Server mode (not mock_aws) so presigned URLs and pyarrow (Lab 04B)
    make real HTTP calls, the same way they would to MinIO."""
    import logging
    from moto.server import ThreadedMotoServer
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    port = _free_port()
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=port, verbose=False)
    server.start()
    os.environ["MINIO_ENDPOINT"] = f"http://127.0.0.1:{port}"
    os.environ.setdefault("MINIO_ACCESS_KEY", "testing")
    os.environ.setdefault("MINIO_SECRET_KEY", "testing")
    os.environ["LABS_BACKEND"] = "moto"
    return server


def backend_name():
    """minio (community MinIO or a fork such as pgsty/minio), aistor (set
    LABS_BACKEND=aistor when running against AIStor), or moto."""
    return os.environ.get("LABS_BACKEND", "minio")


# --------------------------------------------------------------------------
# Bucket and object helpers
# --------------------------------------------------------------------------
def ensure_bucket(s3, bucket=BUCKET, versioning=True):
    try:
        s3.head_bucket(Bucket=bucket)
    except s3.exceptions.ClientError:
        s3.create_bucket(Bucket=bucket)
    if versioning:
        s3.put_bucket_versioning(
            Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
    return bucket


def put_text(s3, key, text, bucket=BUCKET, metadata=None, tags=None):
    """Write text; returns the VersionId so callers can pin exact versions.
    S3 user metadata keys travel lower-cased; keep them lower-case here."""
    kw = {"Bucket": bucket, "Key": key, "Body": text.encode(),
          "Metadata": {k.lower(): str(v) for k, v in (metadata or {}).items()}}
    if tags:
        kw["Tagging"] = "&".join(f"{k}={v}" for k, v in tags.items())
    return s3.put_object(**kw).get("VersionId")


def put_json(s3, key, obj, bucket=BUCKET, metadata=None, tags=None):
    return put_text(s3, key, json.dumps(obj, indent=2, sort_keys=True),
                    bucket=bucket, metadata=metadata, tags=tags)


def get_text(s3, key, bucket=BUCKET, version_id=None, byte_range=None):
    kw = {"Bucket": bucket, "Key": key}
    if version_id:
        kw["VersionId"] = version_id
    if byte_range:
        kw["Range"] = f"bytes={byte_range[0]}-{byte_range[1]}"
    return s3.get_object(**kw)["Body"].read().decode()


def get_json(s3, key, bucket=BUCKET, version_id=None):
    return json.loads(get_text(s3, key, bucket=bucket, version_id=version_id))


def head(s3, key, bucket=BUCKET, version_id=None):
    kw = {"Bucket": bucket, "Key": key}
    if version_id:
        kw["VersionId"] = version_id
    return s3.head_object(**kw)


def exists(s3, key, bucket=BUCKET):
    try:
        s3.head_object(Bucket=bucket, Key=key)
        return True
    except s3.exceptions.ClientError:
        return False


def list_keys(s3, prefix, bucket=BUCKET):
    keys, token = [], None
    while True:
        kw = {"Bucket": bucket, "Prefix": prefix}
        if token:
            kw["ContinuationToken"] = token
        resp = s3.list_objects_v2(**kw)
        keys += [o["Key"] for o in resp.get("Contents", [])]
        if not resp.get("IsTruncated"):
            return keys
        token = resp["NextContinuationToken"]


def list_versions(s3, key, bucket=BUCKET):
    """Every version and delete marker of one key, newest first.
    Each item: {"version", "latest", "delete_marker", "size", "modified"}."""
    out, kw = [], {"Bucket": bucket, "Prefix": key}
    while True:
        resp = s3.list_object_versions(**kw)
        for v in resp.get("Versions", []):
            if v["Key"] == key:
                out.append({"version": v["VersionId"], "latest": v["IsLatest"],
                            "delete_marker": False, "size": v.get("Size", 0),
                            "modified": v["LastModified"]})
        for m in resp.get("DeleteMarkers", []):
            if m["Key"] == key:
                out.append({"version": m["VersionId"], "latest": m["IsLatest"],
                            "delete_marker": True, "size": 0,
                            "modified": m["LastModified"]})
        if not resp.get("IsTruncated"):
            break
        kw["KeyMarker"] = resp["NextKeyMarker"]
        kw["VersionIdMarker"] = resp["NextVersionIdMarker"]
    out.sort(key=lambda v: (v["latest"], v["modified"]), reverse=True)
    return out


def copy_version(s3, key, version_id, dest_key=None, bucket=BUCKET, metadata=None):
    """Server-side copy of one exact version (rollback = copy old over latest)."""
    kw = {"Bucket": bucket, "Key": dest_key or key,
          "CopySource": {"Bucket": bucket, "Key": key, "VersionId": version_id}}
    if metadata is not None:
        kw["Metadata"] = {k.lower(): str(v) for k, v in metadata.items()}
        kw["MetadataDirective"] = "REPLACE"
    return s3.copy_object(**kw).get("VersionId")


class CountingClient:
    """Wraps an S3 client and counts calls by operation, so a lab can show
    the cost of a design (e.g. HEAD-only vs GET-every-body) as a number."""

    def __init__(self, s3):
        self._s3, self.calls = s3, {}

    def __getattr__(self, name):
        attr = getattr(self._s3, name)
        if not callable(attr) or name.startswith("_") or name == "exceptions":
            return attr

        def counted(*a, **kw):
            self.calls[name] = self.calls.get(name, 0) + 1
            return attr(*a, **kw)
        return counted

    def reset(self):
        self.calls = {}

    def total(self, *names):
        return sum(self.calls.get(n, 0) for n in names) if names else sum(self.calls.values())


# --------------------------------------------------------------------------
# Proof: a lab passes only if every check passes
# --------------------------------------------------------------------------
class Proof:
    """Collects PASS/FAIL checks; a lab stops at its first failed check so the
    failure names the exact claim that did not hold."""

    def __init__(self, lab):
        self.lab = lab
        self.checks = []
        self.facts = {}          # numbers a lab measured, for the report
        self.skipped = []        # checks the backend can't show (named, never silent)

    def check(self, name, condition, detail=""):
        status = "PASS" if condition else "FAIL"
        self.checks.append({"name": name, "ok": bool(condition), "detail": str(detail)})
        print(f"  [{status}] {name}" + (f" -- {detail}" if detail else ""))
        assert condition, f"{self.lab}: {name} failed. {detail}"
        return condition

    def skip(self, name, reason):
        self.skipped.append({"name": name, "reason": reason})
        print(f"  [SKIP] {name} -- {reason}")

    def fact(self, key, value):
        self.facts[key] = value
        print(f"  [FACT] {key} = {value}")
        return value

    def step(self, text):
        print(f"  -- {text}")

    def summary(self):
        passed = sum(1 for c in self.checks if c["ok"])
        print(f"{self.lab}: {passed}/{len(self.checks)} checks passed")
        return {"lab": self.lab, "passed": passed, "total": len(self.checks),
                "checks": self.checks, "facts": self.facts, "skipped": self.skipped}


def standalone(run):
    """`python3 labs/labNN_x.py` runs one lab against MinIO;
    `python3 labs/labNN_x.py --moto` runs it against a local moto server."""
    server = start_moto_server() if "--moto" in sys.argv else None
    try:
        if server is None:
            wait_for_endpoint()
        s3 = client_from_env()
        bucket = os.environ.get("LAB_BUCKET", f"agent-labs-{int(time.time())}")
        result = run(s3, bucket=bucket)
        print(f"Bucket used: {bucket}")
        return result
    finally:
        if server is not None:
            server.stop()
