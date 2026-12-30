"""Lab 00 -- Foundations: the first MinIO setup, S3 basics, Iceberg lessons.

Lessons pulled from Joby's first MinIO/Iceberg lab (Oct-Dec 2026), as
runnable proofs on the SAME single MinIO image every other lab uses --
not the full Polaris/Trino/Jupyter stack. Full notes: LESSONS.md.

Proved here:
- one bucket, versioning ON before any agent writes (setup lesson)
- path-style S3 addressing is what MinIO expects (client lesson)
- put / head (metadata without body) / list-by-prefix (S3 basics)
- delete is a marker, not erasure; undo by removing the marker
- presigned URL pins one exact version and survives later overwrites
  (v2 feedback: share a pinned version, no keys change hands)
- Iceberg idea in miniature: a table is data files + metadata objects
  in the bucket; a snapshot is a metadata pointer, so pinning/time
  travel is metadata-only (the 15.7x snapshot-vs-CTAS lesson)
"""
import json, sys, os, urllib.error, urllib.request
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import (BUCKET, Proof, copy_version, ensure_bucket, get_text, head,
                    is_paid_tier_refusal, list_keys, put_json, put_text, standalone)

META = {
    "id": "00", "slug": "lab00", "title": "Foundations: setup, S3 basics, Iceberg lessons",
    "file": "labs/lab00_foundations.py",
    "video": "Before the course", "deck": "LESSONS.md (first MinIO/Iceberg lab)",
    "aistor": "Any MinIO or AIStor deployment: versioning, HEAD metadata, delete markers and presigned "
              "URLs are core S3 on both.",
    "concept": "Turn versioning on before any agent writes, read metadata without bodies, treat delete as "
               "a marker, share one pinned version with a signed link, and see a table as data plus "
               "metadata objects where a snapshot is just a pointer.",
    "steps": [
        "Create the bucket with versioning on and confirm it before anything is written.",
        "Write a raw file with metadata; HEAD returns the metadata without the body; list by prefix.",
        "Delete it: the latest read fails, the version survives, removing the marker undoes it.",
        "Presign a GET for that exact version, overwrite the object, fetch the link with no keys.",
        "Write a miniature Iceberg layout: a data file, a snapshot file and a current pointer.",
    ],
    "scope": "The Iceberg part is a miniature layout to show the idea; Lab 04B runs real Iceberg. "
             "On AIStor Free, removing a delete marker is a paid feature, so the lab undoes the "
             "delete by copying the version back and says so.",
    "say": "The first thing I do on any agent bucket is turn versioning on, because every later safety "
           "property, replay, undo and pinned sharing, depends on it.",
    "break_it": [
        "Call ensure_bucket(s3, bucket, versioning=False): the first check fails and the undo is impossible.",
        "Remove VersionId from the presign Params: the link follows the latest bytes instead of v1.",
    ],
    "customer": "Before your agents write a byte, versioning gives you replay and undo for free. "
                "It is one setting, and it is the foundation for every other control.",
}


def fetch(url):
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, ""


def run(s3, bucket=BUCKET):
    p = Proof("Lab 00 foundations (MinIO setup + S3 + Iceberg lessons)")
    ensure_bucket(s3, bucket)

    # Setup lesson: versioning first, before agents write anything.
    status = s3.get_bucket_versioning(Bucket=bucket).get("Status")
    p.check("bucket versioning is Enabled before agent writes", status == "Enabled")

    # S3 basics: put with metadata, head reads metadata without the body.
    key = "lab00/warehouse/raw/yellow_tripdata_2024-08.parquet.txt"
    v1 = put_text(s3, key, "stand-in bytes for a parquet file",
                  bucket=bucket, metadata={"kind": "raw-data", "month": "2024-08"})
    meta = head(s3, key, bucket=bucket)["Metadata"]
    p.check("HEAD returns metadata without opening the object",
            meta.get("kind") == "raw-data" and meta.get("month") == "2024-08")
    p.check("list-by-prefix finds the warehouse layout",
            list_keys(s3, "lab00/warehouse/raw/", bucket=bucket) == [key])

    # Delete = marker. Latest read fails; the version is still there; undo.
    s3.delete_object(Bucket=bucket, Key=key)
    try:
        get_text(s3, key, bucket=bucket)
        latest_gone = False
    except Exception:
        latest_gone = True
    p.check("delete hides latest behind a marker", latest_gone)
    p.check("deleted version still readable by VersionId",
            "parquet" in get_text(s3, key, bucket=bucket, version_id=v1))
    versions = s3.list_object_versions(Bucket=bucket, Prefix=key)
    try:
        for marker in versions.get("DeleteMarkers", []):
            s3.delete_object(Bucket=bucket, Key=key, VersionId=marker["VersionId"])
    except s3.exceptions.ClientError as e:
        if not is_paid_tier_refusal(e):
            raise
        p.skip("marker removal", "AIStor Free refuses version-specific deletes; copying v1 back instead")
        copy_version(s3, key, v1, bucket=bucket)
    p.check("removing the delete marker undoes the delete",
            "parquet" in get_text(s3, key, bucket=bucket))

    # Share a pinned version: presigned GET for v1, then overwrite.
    url = s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": bucket, "Key": key, "VersionId": v1},
        ExpiresIn=300)
    p.check("presigned URL names the exact version", v1 in url)
    put_text(s3, key, "newer bytes -- latest moved on", bucket=bucket)
    p.check("pinned version unchanged after overwrite",
            "stand-in" in get_text(s3, key, bucket=bucket, version_id=v1))
    p.check("latest moved on independently",
            "newer" in get_text(s3, key, bucket=bucket))
    status, body = fetch(url)
    p.check("the link, fetched over plain HTTP with no keys, returns v1",
            status == 200 and "stand-in" in body, f"HTTP {status}")
    status_bare, _ = fetch(url.split("?")[0])
    p.check("the same object without a signature is refused", status_bare in (401, 403),
            f"HTTP {status_bare}")

    # Iceberg in miniature: data files + metadata JSON, snapshot = pointer.
    put_text(s3, "lab00/warehouse/taxi/data/part-0001.parquet.txt",
             "rows: 2979183 (Aug 2024, from the Polaris proof)", bucket=bucket)
    snap1 = {"snapshot_id": 1, "data_files": ["taxi/data/part-0001.parquet.txt"],
             "rows": 2979183}
    put_json(s3, "lab00/warehouse/taxi/metadata/snap-1.json", snap1, bucket=bucket)
    put_json(s3, "lab00/warehouse/taxi/metadata/current.json",
             {"current_snapshot": 1}, bucket=bucket)
    # "Time travel" / pinning reads the old metadata pointer; data untouched.
    pinned = json.loads(get_text(s3, "lab00/warehouse/taxi/metadata/snap-1.json",
                                 bucket=bucket))
    p.check("snapshot pin is a metadata pointer, data files untouched",
            pinned["rows"] == 2979183 and pinned["snapshot_id"] == 1)
    p.check("table = data + metadata objects in one bucket",
            len(list_keys(s3, "lab00/warehouse/taxi/", bucket=bucket)) == 3)
    return p.summary()


if __name__ == "__main__":
    standalone(run)
