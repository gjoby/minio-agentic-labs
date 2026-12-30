"""Lab 21 -- A model and artifact registry on MinIO, with integrity checks.

Use case: the dispute team fine-tunes a small classifier. Agents load
"the prod model". The registry has to answer: which bytes is prod, which
dataset trained it, are the bytes I downloaded the bytes that were
evaluated, and can we roll back in one step without two people racing.

Proved here: multipart upload with server-side SHA-256 checksums, a
model card that pins the exact artifact version and the dataset version,
an alias (prod) moved by compare-and-swap, a loader that refuses bytes
whose digest doesn't match the card, and a parallel ranged download
whose reassembled bytes match exactly.

Honest scope: the "model" is 12 MB of deterministic bytes, not a trained
network. Throughput numbers are reported as facts, never asserted; they
depend on the server and network. CRC32C and CRC64 checksums need
botocore[crt]; SHA-256 works everywhere.
"""
import concurrent.futures as cf, hashlib, io, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from boto3.s3.transfer import TransferConfig
from common import BUCKET, Proof, ensure_bucket, error_code, get_json, put_json, put_text, standalone

META = {
    "id": "21", "slug": "lab21", "title": "Model registry: checksums, lineage, aliases",
    "file": "labs/lab21_model_registry.py",
    "video": "Use-case lab (AI data: model and dataset storage)", "deck": "Deck Module 2 and AIStor AIHub",
    "aistor": "AIStor AIHub (a Hugging Face-compatible model and dataset store inside AIStor) and S3 "
              "additional checksums. Here: plain S3 multipart, SHA-256 checksums, model cards and aliases.",
    "concept": "A model is an object version plus a card that pins its digest and its training data "
               "version. Agents load by alias, the loader checks the digest, and promotion is an atomic "
               "pointer swap that two people can't race.",
    "steps": [
        "Write a dataset snapshot; upload a 12 MB model in 5 MB parts with SHA-256 checksums.",
        "Write a model card pinning the artifact version, its SHA-256, part count and dataset version.",
        "Promote v1 to prod with a create-only alias; upload v2 and promote it with If-Match.",
        "A second promoter on a stale alias gets 412 instead of silently undoing the first.",
        "Corrupt the latest bytes: the loader refuses them; the card's pinned version still loads.",
        "Download in parallel ranges and reassemble: the digest matches; report MB/s single versus parallel.",
        "Roll prod back to v1 in one compare-and-swap.",
    ],
    "scope": "Synthetic bytes stand in for a model. Throughput is reported, not asserted. AIHub adds the "
             "Hugging Face API on top; the storage guarantees shown here are the same.",
    "say": "Agents load models by alias, and the loader checks the digest pinned in the model card, so "
           "the bytes in production are provably the bytes that were evaluated.",
    "break_it": [
        "Skip the digest check in load(): the corrupted latest bytes are loaded silently.",
        "Promote without IfMatch: the stale promoter rolls prod back without anyone noticing.",
    ],
    "customer": "You can prove which model and which training data produced a decision, roll back in one "
                "step, and never serve bytes that differ from what was tested.",
}

MODEL = "lab21/models/dispute-classifier/model.safetensors"
CARDS = "lab21/models/dispute-classifier/cards/"
ALIAS = "lab21/models/dispute-classifier/aliases/prod.json"
DATASET = "lab21/datasets/disputes/2026-12.parquet"
PART = 5 * 1024 * 1024


def model_bytes(seed, size=12 * 1024 * 1024):
    out, block = bytearray(), hashlib.sha256(seed.encode()).digest()
    while len(out) < size:
        block = hashlib.sha256(block).digest()
        out += block * 64
    return bytes(out[:size])


def upload(s3, bucket, data):
    cfg = TransferConfig(multipart_threshold=PART, multipart_chunksize=PART, use_threads=True)
    s3.upload_fileobj(io.BytesIO(data), bucket, MODEL, Config=cfg,
                      ExtraArgs={"ChecksumAlgorithm": "SHA256"})
    return s3.head_object(Bucket=bucket, Key=MODEL, ChecksumMode="ENABLED")


def write_card(s3, bucket, name, version, data, dataset_version, metrics):
    card = {"name": name, "artifact": {"key": MODEL, "version": version,
                                       "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)},
            "dataset": {"key": DATASET, "version": dataset_version}, "metrics": metrics}
    put_json(s3, f"{CARDS}{name}.json", card, bucket=bucket)
    return card


def set_alias(s3, bucket, card_name, etag=None):
    body = json.dumps({"card": f"{CARDS}{card_name}.json"}).encode()
    kw = {"IfMatch": etag} if etag else {"IfNoneMatch": "*"}
    try:
        return s3.put_object(Bucket=bucket, Key=ALIAS, Body=body, **kw)["ETag"]
    except s3.exceptions.ClientError as e:
        if error_code(e) in ("PreconditionFailed", "412", "ConditionalRequestConflict"):
            return None
        raise


def load(s3, bucket, version=None):
    """Load prod: alias -> card -> pinned version; refuse a digest mismatch.
    version=None reads the latest bytes (what a careless loader would do)."""
    card = get_json(s3, get_json(s3, ALIAS, bucket=bucket)["card"], bucket=bucket)
    kw = {"Bucket": bucket, "Key": MODEL}
    if version != "latest":
        kw["VersionId"] = card["artifact"]["version"]
    data = s3.get_object(**kw)["Body"].read()
    if hashlib.sha256(data).hexdigest() != card["artifact"]["sha256"]:
        raise ValueError(f"digest mismatch for {card['name']}: refusing to load. "
                         f"Next step: load the pinned version {card['artifact']['version'][:8]}.")
    return card["name"], data


def parallel_get(s3, bucket, version, size, workers=4):
    ranges = [(i, min(i + PART, size) - 1) for i in range(0, size, PART)]

    def get(r):
        return s3.get_object(Bucket=bucket, Key=MODEL, VersionId=version,
                             Range=f"bytes={r[0]}-{r[1]}")["Body"].read()
    with cf.ThreadPoolExecutor(workers) as ex:
        return b"".join(ex.map(get, ranges)), len(ranges)


def run(s3, bucket=BUCKET):
    p = Proof("Lab 21 model registry")
    ensure_bucket(s3, bucket)

    p.step("dataset, model v1, card")
    ds_v = put_text(s3, DATASET, "stand-in for 2,400 labeled disputes", bucket=bucket,
                    metadata={"rows": "2400", "labeler": "risk-ops"})
    v1_bytes = model_bytes("v1")
    h1 = upload(s3, bucket, v1_bytes)
    parts = h1["ETag"].strip('"').split("-")[-1]
    p.check("the model was uploaded in parts with a server-side SHA-256 checksum",
            parts == "3" and bool(h1.get("ChecksumSHA256")), f"{parts} parts, checksum {h1.get('ChecksumSHA256')}")
    card1 = write_card(s3, bucket, "v1", h1["VersionId"], v1_bytes, ds_v, {"f1": 0.91})
    p.check("the model card pins the artifact version, its digest and the dataset version",
            card1["artifact"]["version"] == h1["VersionId"] and card1["dataset"]["version"] == ds_v)

    p.step("promotion by compare-and-swap")
    e1 = set_alias(s3, bucket, "v1")
    p.check("v1 becomes prod through a create-only alias", bool(e1) and load(s3, bucket)[0] == "v1")
    v2_bytes = model_bytes("v2")
    h2 = upload(s3, bucket, v2_bytes)
    write_card(s3, bucket, "v2", h2["VersionId"], v2_bytes, ds_v, {"f1": 0.94})
    e2 = set_alias(s3, bucket, "v2", etag=e1)
    stale = set_alias(s3, bucket, "v1", etag=e1)               # a second promoter, stale view
    p.check("v2 is promoted with If-Match; a stale promoter is refused instead of undoing it",
            bool(e2) and stale is None and load(s3, bucket)[0] == "v2")

    p.step("integrity: refuse bytes that differ from the card")
    s3.put_object(Bucket=bucket, Key=MODEL, Body=v2_bytes[:-16] + b"\x00" * 16)   # corrupted overwrite
    try:
        load(s3, bucket, version="latest")
        refused = False
    except ValueError as e:
        refused = "Next step" in str(e)
    p.check("a loader that reads the latest bytes refuses them: the digest doesn't match the card", refused)
    name, data = load(s3, bucket)
    p.check("loading the card's pinned version still works and matches the digest",
            name == "v2" and hashlib.sha256(data).hexdigest() == hashlib.sha256(v2_bytes).hexdigest())

    p.step("parallel ranged download")
    t0 = time.perf_counter()
    single = s3.get_object(Bucket=bucket, Key=MODEL, VersionId=h2["VersionId"])["Body"].read()
    t_single = time.perf_counter() - t0
    t0 = time.perf_counter()
    joined, n = parallel_get(s3, bucket, h2["VersionId"], len(v2_bytes))
    t_par = time.perf_counter() - t0
    p.check("the parallel ranged download reassembles byte-for-byte",
            joined == single == v2_bytes, f"{n} ranges")
    mb = len(v2_bytes) / 1e6
    p.fact("single_get_MBps", round(mb / t_single, 1))
    p.fact("parallel_4_ranges_MBps", round(mb / t_par, 1))

    p.step("roll back in one step")
    cur = s3.head_object(Bucket=bucket, Key=ALIAS)["ETag"]
    p.check("prod rolls back to v1 in one compare-and-swap",
            bool(set_alias(s3, bucket, "v1", etag=cur)) and load(s3, bucket)[0] == "v1")
    return p.summary()


if __name__ == "__main__":
    standalone(run)
