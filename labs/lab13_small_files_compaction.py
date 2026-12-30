"""Lab 13 -- small-files compaction, measured.

Agent/event writers love tiny objects: one JSON per event. Readers pay
per object: LIST + one GET per file, so 120 events = 121 requests.
Compaction rewrites them into ONE NDJSON object and swaps a manifest
pointer; readers then pay 2 requests. Same rows, same checksum --
measured from real client calls (v3), not asserted. This is the small-files lesson from the
Iceberg lab, finally proved (LESSONS.md marked it not-yet-proved).

Honest scope: request counts are exact; wall time is reported, not
asserted (it varies by server). Originals are kept (versioned bucket),
so compaction is reversible until a lifecycle rule expires them --
exactly how Iceberg compaction + snapshot expiry works.
"""
import hashlib, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import (BUCKET, CountingClient, Proof, ensure_bucket, get_json, get_text, list_keys,
                    put_json, put_text, standalone)

META = {
    "id": "13", "slug": "lab13", "title": "Small-files compaction, measured",
    "file": "labs/lab13_small_files_compaction.py",
    "video": "Expansion (Tables course)", "deck": "LESSONS.md small-files lesson",
    "aistor": "AIStor Tables runs Iceberg compaction for you. Here: the same idea by hand, so the "
              "request tax is visible.",
    "concept": "Agents and event writers create one tiny object per event. Readers pay per object. "
               "Compacting into one file behind a manifest pointer collapses the request count with the "
               "same rows and checksum.",
    "steps": [
        "Write 120 event objects, one per event.",
        "Read them back through a counting client: 1 LIST plus 120 GETs, counted from real calls.",
        "Compact into one NDJSON object and swap a manifest pointer.",
        "Read through the manifest: 2 GETs, counted. Rows, checksum and amount total match.",
        "Keep the originals so compaction stays reversible until a lifecycle rule expires them.",
    ],
    "scope": "Request counts are counted from real client calls (v3 fix: v1 computed them with a "
             "formula). Wall time is reported, not asserted.",
    "say": "On an agent event stream I measured the small-files tax: 121 requests to read 120 events, "
           "2 after compaction, with identical rows and checksum.",
    "break_it": [
        "Skip compact(): the second read finds no manifest and the lab fails at that step.",
        "Change one event after compaction: the checksum check catches the drift.",
    ],
    "customer": "Agents produce small files by nature. Compaction is where most of your request bill "
                "and query latency goes back down, and Iceberg on AIStor Tables does it for you.",
}

N = 120
SRC = "lab13/events/"            # one tiny object per event
COMPACTED = "lab13/compacted/events.ndjson"
MANIFEST = "lab13/manifest.json"  # the pointer readers follow


def _events():
    return [{"seq": i, "case": "CASE-1042", "kind": "capture" if i % 3 else "auth",
             "amount_cents": 1000 + i} for i in range(N)]


def _checksum(rows):
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()[:16]


def read_small(s3, bucket):
    """Reader before compaction: LIST + GET per object. Returns (rows, requests, secs).
    Requests are counted from the client's real calls, not computed."""
    c = CountingClient(s3)
    t0 = time.perf_counter()
    keys = sorted(list_keys(c, SRC, bucket=bucket))
    rows = [json.loads(get_text(c, k, bucket=bucket)) for k in keys]
    return rows, c.total(), time.perf_counter() - t0


def read_compacted(s3, bucket):
    """Reader after compaction: GET manifest + GET the one NDJSON object (counted)."""
    c = CountingClient(s3)
    t0 = time.perf_counter()
    manifest = get_json(c, MANIFEST, bucket=bucket)
    body = get_text(c, manifest["data_key"], bucket=bucket)
    rows = [json.loads(line) for line in body.splitlines() if line]
    return rows, c.total(), time.perf_counter() - t0


def compact(s3, bucket):
    rows, _, _ = read_small(s3, bucket)
    ndjson = "\n".join(json.dumps(r, sort_keys=True) for r in rows)
    version = put_text(s3, COMPACTED, ndjson, bucket=bucket,
                       metadata={"rows": str(len(rows)), "checksum": _checksum(rows)})
    put_json(s3, MANIFEST, {"data_key": COMPACTED, "rows": len(rows),
                            "checksum": _checksum(rows), "version": version},
             bucket=bucket)
    return rows


def run(s3, bucket=BUCKET):
    p = Proof("Lab 13 small-files compaction")
    ensure_bucket(s3, bucket)
    for ev in _events():
        put_json(s3, f"{SRC}{ev['seq']:04d}.json", ev, bucket=bucket)

    small_keys = list_keys(s3, SRC, bucket=bucket)
    p.check("writer produced many small objects", len(small_keys) == N,
            f"{len(small_keys)} objects for {N} events")
    rows_before, req_before, t_before = read_small(s3, bucket)
    p.check("small-file read pays per object", req_before == N + 1,
            f"{req_before} requests (1 LIST + {N} GET), {t_before*1000:.0f} ms")

    compact(s3, bucket)
    rows_after, req_after, t_after = read_compacted(s3, bucket)
    p.check("compacted read is manifest + one object", req_after == 2,
            f"{req_after} requests, {t_after*1000:.0f} ms")
    p.check("request count collapses", req_after * 10 < req_before,
            f"{req_before} -> {req_after} requests ({req_before/req_after:.0f}x fewer)")
    p.check("same rows after compaction", rows_after == rows_before,
            f"{len(rows_after)} rows")
    p.check("checksum identical before/after",
            _checksum(rows_after) == _checksum(rows_before), _checksum(rows_after))
    p.check("amount total preserved",
            sum(r["amount_cents"] for r in rows_after)
            == sum(r["amount_cents"] for r in rows_before))
    manifest = get_json(s3, MANIFEST, bucket=bucket)
    p.check("manifest pins rows + checksum + version",
            manifest["rows"] == N and manifest["checksum"] == _checksum(rows_after)
            and bool(manifest["version"]))
    p.check("originals retained (compaction reversible)",
            len(list_keys(s3, SRC, bucket=bucket)) == N,
            "expire them later with a lifecycle rule, like snapshot expiry")
    print(f"  Measured: {N} objects/{req_before} requests/{t_before*1000:.0f} ms "
          f"-> 1 object/{req_after} requests/{t_after*1000:.0f} ms. "
          f"Bytes moved are ~the same; requests are the tax.")
    return p.summary()


if __name__ == "__main__":
    standalone(run)
