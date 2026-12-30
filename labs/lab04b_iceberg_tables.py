"""Lab 04B -- Module 04: the same findings story on real Apache Iceberg tables.

Lab 04 proved why agents want snapshots with plain objects. This lab uses
the real table format: pyiceberg writes Parquet data files and Iceberg
metadata into the MinIO bucket, every append is a snapshot, the reviewer
reads the pinned snapshot by ID, and the schema evolves without breaking
old snapshots.

Honest scope: the catalog here is pyiceberg's SQL catalog in a local SQLite
file, because community MinIO has no catalog. AIStor Tables builds the
Iceberg REST catalog into the object store (at /_iceberg, SigV4 signing name
s3tables). Swapping is a catalog config change; the Table API below stays
the same. See the Hello Tables lab for the AIStor REST catalog version.

Needs: pip install -r requirements-iceberg.txt   (pyiceberg, pyarrow, sqlalchemy)
"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import BUCKET, Proof, credentials, endpoint, ensure_bucket, list_keys, standalone

META = {
    "id": "04B", "slug": "lab04b", "title": "Tables on real Apache Iceberg",
    "file": "labs/lab04b_iceberg_tables.py", "optional": True,
    "video": "Course video 04", "deck": "Deck Module 4 (Tables), Hello Tables course",
    "aistor": "AIStor Tables: the Iceberg REST catalog built into AIStor. Here: real Iceberg data and "
              "metadata on MinIO, with a local SQL catalog standing in for the REST catalog.",
    "concept": "Each append is an Iceberg snapshot. Pin the snapshot ID at intake, query it later by ID, "
               "and evolve the schema without breaking what was pinned. The metadata and Parquet files are "
               "ordinary objects in the bucket.",
    "steps": [
        "Create a catalog whose warehouse is s3://<bucket>/lab04b/warehouse on MinIO.",
        "Create namespace investigator and table findings with four columns.",
        "Append run-001 rows (snapshot S1), pin S1 to CASE-1042, append run-002 rows (snapshot S2).",
        "Scan by snapshot ID: S1 has 2 rows, current has 3; the reviewer diff finds the new case.",
        "Add an optional confidence column; the pinned snapshot still reads with the old columns.",
        "List the bucket: Iceberg metadata JSON and Parquet data files are plain objects.",
    ],
    "scope": "SQL catalog in SQLite, not the AIStor REST catalog. Single writer; Iceberg's optimistic "
             "commit handles concurrent writers, which this lab does not exercise.",
    "say": "On Iceberg the snapshot pin is a first-class ID: the reviewer queries the table exactly as it "
           "was at decision time, and the schema can grow without breaking that.",
    "break_it": [
        "Scan without snapshot_id in the reviewer step: the pinned view and current view become the same.",
        "Make the new column required instead of optional: Iceberg refuses the schema change.",
    ],
    "customer": "Your agents get a real table with time travel on the same object store, readable by "
                "Spark, Trino or Dremio as well, with no separate database to run.",
}


def _catalog(warehouse, db_path):
    from pyiceberg.catalog.sql import SqlCatalog
    ak, sk = credentials()
    return SqlCatalog("labs", **{
        "uri": f"sqlite:///{db_path}",
        "warehouse": warehouse,
        "s3.endpoint": endpoint(),
        "s3.access-key-id": ak,
        "s3.secret-access-key": sk,
        "s3.region": os.environ.get("MINIO_REGION", "us-east-1"),
        "s3.force-virtual-addressing": "false",
    })


def available():
    try:
        import pyiceberg, pyarrow, sqlalchemy  # noqa: F401
        return True
    except ImportError:
        return False


def run(s3, bucket=BUCKET):
    import pyarrow as pa
    from pyiceberg.schema import Schema
    from pyiceberg.types import DoubleType, NestedField, StringType

    p = Proof("Lab 04B iceberg tables")
    ensure_bucket(s3, bucket, versioning=False)   # Iceberg versions by snapshot, not object version
    warehouse = f"s3://{bucket}/lab04b/warehouse"
    db = os.path.join(tempfile.mkdtemp(prefix="lab04b-"), "catalog.db")
    cat = _catalog(warehouse, db)

    p.step("namespace and table")
    cat.create_namespace_if_not_exists("investigator")
    schema = Schema(
        NestedField(1, "case", StringType(), required=False),
        NestedField(2, "verdict", StringType(), required=False),
        NestedField(3, "evidence_key", StringType(), required=False),
        NestedField(4, "run", StringType(), required=False),
    )
    tbl = cat.create_table("investigator.findings", schema=schema)
    p.check("table created in the MinIO warehouse", tbl.location().startswith(warehouse), tbl.location())

    def batch(rows):
        return pa.Table.from_pylist(rows, schema=pa.schema([
            ("case", pa.string()), ("verdict", pa.string()),
            ("evidence_key", pa.string()), ("run", pa.string())]))

    p.step("two runs, two snapshots")
    tbl.append(batch([
        {"case": "CASE-1041", "verdict": "open", "evidence_key": "e/1041", "run": "run-001"},
        {"case": "CASE-1042", "verdict": "confirmed", "evidence_key": "e/1042", "run": "run-001"}]))
    s1 = tbl.current_snapshot().snapshot_id
    pinned_case = {"case": "CASE-1042", "pinned_snapshot": s1}
    tbl.append(batch([
        {"case": "CASE-1043", "verdict": "open", "evidence_key": "e/1043", "run": "run-002"}]))
    tbl = cat.load_table("investigator.findings")
    s2 = tbl.current_snapshot().snapshot_id
    p.check("each append is its own snapshot", s1 != s2 and len(tbl.history()) == 2,
            f"S1={s1} S2={s2}")

    p.step("reviewer reads pinned and current by snapshot ID")
    pinned = tbl.scan(snapshot_id=pinned_case["pinned_snapshot"]).to_arrow().to_pylist()
    now = tbl.scan().to_arrow().to_pylist()
    p.check("the pinned snapshot has the decision-time rows", len(pinned) == 2)
    p.check("current has the later row too", len(now) == 3)
    added = sorted({r["case"] for r in now} - {r["case"] for r in pinned})
    p.check("reviewer diff by snapshot finds the new case", added == ["CASE-1043"], str(added))
    open_now = tbl.scan(row_filter="verdict == 'open'", selected_fields=("case",)).to_arrow()
    p.check("a filtered, column-limited scan returns only what the tool asked for",
            sorted(open_now.column("case").to_pylist()) == ["CASE-1041", "CASE-1043"] and
            open_now.column_names == ["case"])

    p.step("schema evolution keeps old snapshots readable")
    with tbl.update_schema() as upd:
        upd.add_column("confidence", DoubleType(), doc="0..1, written by the investigator")
    tbl = cat.load_table("investigator.findings")
    p.check("new optional column added", "confidence" in [f.name for f in tbl.schema().fields])
    old = tbl.scan(snapshot_id=s1).to_arrow()
    p.check("the pinned snapshot still reads after the schema change", old.num_rows == 2,
            ", ".join(old.column_names))

    p.step("it is all objects in the bucket")
    keys = list_keys(s3, "lab04b/warehouse/", bucket=bucket)
    meta = [k for k in keys if k.endswith(".metadata.json")]
    data = [k for k in keys if k.endswith(".parquet")]
    p.check("Iceberg metadata JSON files are objects in MinIO", len(meta) >= 3, f"{len(meta)} files")
    p.check("Parquet data files are objects in MinIO", len(data) >= 2, f"{len(data)} files")
    p.fact("iceberg_snapshots", len(tbl.history()))
    return p.summary()


if __name__ == "__main__":
    standalone(run)
