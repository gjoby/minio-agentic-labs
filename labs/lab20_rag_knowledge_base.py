"""Lab 20 -- A RAG knowledge base kept in MinIO, with versioned citations.

Use case: the investigator answers policy questions from the company's
knowledge base. Retrieval has to be auditable (which exact version of
which document was used), respect access (restricted documents never
reach the reviewer), and stay fresh (an edited policy is re-indexed, and
only that one).

Everything lives in the bucket: source documents as versioned objects,
the vector index as a Parquet object (pyarrow), and each index build is
itself an object version, so you can replay what retrieval returned last
month. Embeddings are a deterministic hashing embedding (no model, no
key) so every number is reproducible; swap in a real embedding model and
nothing about the storage layout changes.

Honest scope: brute-force cosine over a few dozen chunks; a real corpus
would use an ANN index (LanceDB, a vector database, or AIStor's own
vector features). The DuckDB step reads the index straight from MinIO
with its httpfs extension when that can be loaded, and is skipped with a
reason otherwise.
"""
import hashlib, io, math, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import (BUCKET, Proof, credentials, endpoint, ensure_bucket, get_text, head, is_moto,
                    list_versions, put_text, standalone)

META = {
    "id": "20", "slug": "lab20", "title": "RAG knowledge base with versioned citations",
    "file": "labs/lab20_rag_knowledge_base.py",
    "video": "Use-case lab (Data and memory: knowledge)", "deck": "Deck Module 2 (data shapes)",
    "aistor": "AIStor as the store behind RAG: source documents, Parquet or Lance indexes and model files "
              "in one namespace, read by any engine. Here: boto3, pyarrow and optional DuckDB.",
    "concept": "Keep the documents, the index and every index build in object storage. Each retrieved "
               "chunk cites a document key and version, access labels filter results before the model "
               "sees them, and a version check finds exactly which documents need re-indexing.",
    "steps": [
        "Write six policy documents with owner and classification metadata.",
        "Chunk and embed them; write the index as one Parquet object in MinIO.",
        "Run five labeled questions: measure hit@1 and resolve each citation to its exact version.",
        "Ask a restricted question as the reviewer and as the investigator: only the investigator sees it.",
        "Edit the refund policy: the staleness check flags exactly that document, and only it is re-embedded.",
        "Answer again from the new index, then replay the old index version for an audit.",
        "Optional: DuckDB reads the index Parquet straight from MinIO and counts chunks by classification.",
    ],
    "scope": "Deterministic hashing embeddings and brute-force search, so results are reproducible. "
             "Retrieval quality depends on the real embedding model you choose; the storage pattern doesn't.",
    "say": "In my RAG lab every answer cites a document version, restricted documents are filtered before "
           "the model sees them, and an edited policy triggers a re-index of just that document.",
    "break_it": [
        "Drop the classification filter in search(): the reviewer gets the restricted KYC chunk.",
        "Re-index everything on every change: the 're-embedded only one document' check fails.",
    ],
    "customer": "Your RAG answers become auditable: you can show which version of which policy the agent "
                "used last month, and an edit re-indexes one document instead of the whole corpus.",
}

KB = "lab20/kb/"
INDEX = "lab20/index/chunks.parquet"
DIM = 512
STOP = set("a an the is are be of to in on for with and or by it its at as from that this must may "
           "how what when who which before after within need needs".split())

DOCS = {
    "refund-policy.md": ("public", "Duplicate captures are refunded in full within 5 business days. "
                                   "Partial refunds need a supervisor approval."),
    "chargeback-rules.md": ("public", "A chargeback must be answered within 10 days. "
                                      "Attach the gateway log and the customer receipt."),
    "gateway-retry-runbook.md": ("public", "When the gateway times out it may retry the capture. "
                                           "Check the capture count before refunding."),
    "kyc-identity.md": ("restricted", "Identity verification uses the customer's government ID scan. "
                                      "Only investigators may open ID scans."),
    "address-change.md": ("public", "Before an address change, send a one-time code to the old phone. "
                                    "Never change the address on an email request alone."),
    "password-reset.md": ("public", "A password reset right after an email change is an account takeover "
                                    "signal. Freeze payouts and call the customer."),
}
LABELED = [
    ("how fast are duplicate captures refunded", "refund-policy.md"),
    ("deadline to answer a chargeback", "chargeback-rules.md"),
    ("gateway timed out and retried the capture", "gateway-retry-runbook.md"),
    ("password reset after an email change", "password-reset.md"),
    ("one-time code for an address change", "address-change.md"),
]
ROLES = {"investigator": {"public", "restricted"}, "reviewer": {"public"}}


def available():
    try:
        import pyarrow  # noqa: F401
        return True
    except ImportError:
        return False


def tokens(text):
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in STOP:
            continue
        out.append(w[:-1] if w.endswith("s") and len(w) > 3 else w)   # tiny stemmer
    return out


def embed(text):
    v = [0.0] * DIM
    for t in tokens(text):
        h = int(hashlib.md5(t.encode()).hexdigest(), 16)
        v[h % DIM] += 1.0 if (h >> 9) & 1 else -1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def chunks_for(s3, bucket, name):
    key = KB + name
    h = head(s3, key, bucket=bucket)
    text = get_text(s3, key, bucket=bucket, version_id=h["VersionId"])
    cls = h["Metadata"].get("classification", "public")
    return [{"doc_key": key, "doc_version": h["VersionId"], "chunk": i, "text": s.strip(),
             "classification": cls, "embedding": embed(s)}
            for i, s in enumerate(re.split(r"(?<=\.)\s+", text)) if s.strip()]


def write_index(s3, bucket, rows):
    import pyarrow as pa, pyarrow.parquet as pq
    buf = io.BytesIO()
    pq.write_table(pa.Table.from_pylist(rows), buf)
    return s3.put_object(Bucket=bucket, Key=INDEX, Body=buf.getvalue(),
                         Metadata={"rows": str(len(rows)), "embedding": f"hash-{DIM}"})["VersionId"]


def read_index(s3, bucket, version=None):
    import pyarrow.parquet as pq
    kw = {"Bucket": bucket, "Key": INDEX, **({"VersionId": version} if version else {})}
    return pq.read_table(io.BytesIO(s3.get_object(**kw)["Body"].read())).to_pylist()


def search(index, query, role, k=1):
    q = embed(query)
    allowed = ROLES[role]
    scored = [(sum(a * b for a, b in zip(q, r["embedding"])), r) for r in index
              if r["classification"] in allowed]                       # access filter first
    return [r for _, r in sorted(scored, key=lambda x: -x[0])[:k]]


def stale_docs(s3, bucket, index):
    indexed = {r["doc_key"]: r["doc_version"] for r in index}
    return sorted(k for k, v in indexed.items() if head(s3, k, bucket=bucket)["VersionId"] != v)


def run(s3, bucket=BUCKET):
    p = Proof("Lab 20 RAG knowledge base")
    ensure_bucket(s3, bucket)

    p.step("documents and the index, all in MinIO")
    for name, (cls, text) in DOCS.items():
        put_text(s3, KB + name, text, bucket=bucket, metadata={"classification": cls, "owner": "risk-ops"})
    rows = [c for name in DOCS for c in chunks_for(s3, bucket, name)]
    v_index1 = write_index(s3, bucket, rows)
    index = read_index(s3, bucket)
    p.check("the index is one Parquet object in MinIO with every chunk",
            len(index) == len(rows) and head(s3, INDEX, bucket=bucket)["Metadata"]["rows"] == str(len(rows)),
            f"{len(rows)} chunks from {len(DOCS)} documents")

    p.step("labeled retrieval and citations")
    hits = 0
    for q, want in LABELED:
        top = search(index, q, "investigator")[0]
        ok = top["doc_key"] == KB + want
        hits += ok
        print(f"    {q!r:48s} -> {top['doc_key'].rsplit('/', 1)[-1]} {'ok' if ok else 'MISS'}")
    p.check("hit@1 on the labeled questions", hits == len(LABELED), f"{hits}/{len(LABELED)}")
    p.fact("hit_at_1", f"{hits}/{len(LABELED)}")
    cited = search(index, LABELED[0][0], "investigator")[0]
    p.check("each citation resolves to the exact document version that holds the chunk",
            cited["text"] in get_text(s3, cited["doc_key"], bucket=bucket, version_id=cited["doc_version"]),
            f"{cited['doc_key'].rsplit('/', 1)[-1]}@{cited['doc_version'][:8]}")

    p.step("access labels are applied before the model sees anything")
    q = "government ID scan for identity verification"
    inv = search(index, q, "investigator")[0]
    rev = search(index, q, "reviewer", k=len(index))
    p.check("the investigator retrieves the restricted KYC chunk",
            inv["doc_key"].endswith("kyc-identity.md"))
    p.check("the reviewer never receives a restricted chunk, at any rank",
            all(r["classification"] == "public" for r in rev), f"{len(rev)} chunks visible to the reviewer")

    p.step("freshness: re-index only what changed")
    put_text(s3, KB + "refund-policy.md", "Duplicate captures are refunded in full within 10 business days. "
             "Partial refunds need a supervisor approval.", bucket=bucket,
             metadata={"classification": "public", "owner": "risk-ops"})
    stale = stale_docs(s3, bucket, index)
    p.check("the version check flags exactly the edited document", stale == [KB + "refund-policy.md"], str(stale))
    keep = [r for r in index if r["doc_key"] not in stale]
    fresh = [c for k in stale for c in chunks_for(s3, bucket, k.rsplit("/", 1)[-1])]
    reembedded = {r["doc_key"] for r in fresh}
    write_index(s3, bucket, keep + fresh)
    new_index = read_index(s3, bucket)
    p.check("only that one document was re-embedded", len(reembedded) == 1,
            f"{len(fresh)} chunks re-embedded, {len(keep)} kept")
    now = search(new_index, LABELED[0][0], "investigator")[0]
    p.check("the answer now cites the new version and says 10 business days",
            "10 business days" in now["text"] and now["doc_version"] != cited["doc_version"])
    old = search(read_index(s3, bucket, version=v_index1), LABELED[0][0], "investigator")[0]
    p.check("replaying the earlier index version shows what retrieval said before the edit",
            "5 business days" in old["text"] and old["doc_version"] == cited["doc_version"])
    p.fact("index_versions", len(list_versions(s3, INDEX, bucket=bucket)))

    p.step("optional: DuckDB reads the index straight from MinIO")
    why = _duckdb_counts(bucket)
    if isinstance(why, str):
        p.skip("DuckDB counts chunks by classification from s3://", why)
    else:
        p.check("DuckDB counts chunks by classification from s3://",
                why.get("public", 0) + why.get("restricted", 0) == len(new_index), str(why))
    return p.summary()


def _duckdb_counts(bucket):
    """Returns {classification: count}, or a reason string when DuckDB can't run."""
    if is_moto():
        return "moto stand-in: run on MinIO for the DuckDB step"
    try:
        import duckdb
    except ImportError:
        return "pip install duckdb to run this step"
    from urllib.parse import urlsplit
    u = urlsplit(endpoint())
    ak, sk = credentials()
    try:
        con = duckdb.connect()
        con.execute("INSTALL httpfs; LOAD httpfs;")
        con.execute(f"SET s3_endpoint='{u.netloc}'; SET s3_use_ssl={'true' if u.scheme == 'https' else 'false'};"
                    f"SET s3_url_style='path'; SET s3_region='us-east-1';")
        con.execute("SET s3_access_key_id=?", [ak])
        con.execute("SET s3_secret_access_key=?", [sk])
        rows = con.execute(f"SELECT classification, count(*) FROM read_parquet('s3://{bucket}/{INDEX}') "
                           "GROUP BY 1").fetchall()
        return dict(rows)
    except Exception as e:
        return f"DuckDB httpfs unavailable here ({type(e).__name__}); it needs extensions.duckdb.org"


if __name__ == "__main__":
    standalone(run)
