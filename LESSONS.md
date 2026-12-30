# Lessons pulled in from the first MinIO / S3 / Iceberg lab

Just the lessons — not the full stack. The original lab ran 8 containers
(MinIO + Polaris catalog + Trino + Jupyter + setup jobs) on Hetzner for
the Apache Iceberg course (Oct–Dec 2026). This repo keeps **one image**
(community MinIO) and **one repo**; everything below is either proved by
Lab 00 / Lab 04B or recorded here so it is not relearned the hard way.

## MinIO setup lessons

- **The official community image disappeared.** MinIO Inc. deleted the
  `minio/minio` Docker Hub images (Sep 2025) and archived the community
  edition; the Quay replacement returned 401, and the Quay tags that did
  resolve were commercial AIStor releases, not community builds. The
  image that worked in the Iceberg stack is the community rebuild
  **`pgsty/minio:latest`** (AGPLv3) — that is the single image in this
  repo's `docker-compose.yml`, overridable via `MINIO_IMAGE`.
- **Loopback only.** S3 API 127.0.0.1:9000, console 127.0.0.1:9001;
  reach the console through an SSH tunnel. Learning servers are never
  publicly exposed.
- **Bucket setup is a step, not magic.** The course stack had a one-shot
  `setup-minio` job (mc alias → create `warehouse` bucket → list it).
  Here `common.ensure_bucket` does the same job in code, and turns
  **versioning on before any agent writes** (Lab 00 proves it).
- **Credentials live in a server-only `.env`** (`chmod 600`, gitignored).
  Changing the root password after first start does not reset the stored
  credentials — `docker compose down -v` wipes the volume if you must.
- **Snapshot before shutdown.** The Iceberg server was snapshotted
  (`iceberg-2026-12-07`) and restored from snapshot with a new IP;
  update `~/.ssh/config` and expect a host-key warning on a recycled IP.
  Plain `docker compose down`, never `-v`, unless wiping on purpose.

## S3 lessons (proved in Lab 00 / Lab 03)

- **Path-style addressing** (`bucket` in the path, not the hostname) is
  what MinIO expects from boto3; virtual-host style fails quietly.
- **Prefixes are the folder system.** `warehouse/raw/`, `taxi/data/`,
  `taxi/metadata/` — layout is a naming convention enforced by code and
  policies, not by the store.
- **HEAD before GET.** Metadata set at upload (kind, month, case, run)
  routes tools without opening bodies.
- **Delete is a marker** on a versioned bucket: latest read fails, the
  version survives, removing the marker undoes the delete.
- **Presigned URLs pin exact versions.** Share `VersionId` in the signed
  URL and later overwrites cannot change what the reviewer sees; no keys
  change hands (Lab 00). Edited/expired links are refused by a real
  server signature check — moto does not verify signatures, MinIO does.
- **Queue events arrive twice.** Dedupe by **key + version**, not version
  alone (v2 feedback fix, Lab 03).

## Iceberg lessons (proved in Lab 00 miniature + Lab 04B real)

- **Storage ≠ catalog.** MinIO holds data + metadata objects; the
  catalog (Polaris in the course, SQLite SQL catalog in Lab 04B, AIStor
  Tables REST catalog in the product) tracks which metadata is current.
  Losing the catalog namespace loses the table even though every object
  survives — exactly what happened to the E1.2 `taxi` tables (Dec 5).
- **A snapshot is a metadata pointer.** Registering existing Parquet via
  snapshot/`add_files` rewrites nothing: measured **0.46s vs 7.24s CTAS
  (15.7×)** on 3,307,234 rows, identical counts. Pinning a snapshot ID
  at decision time is therefore nearly free (Lab 04/04B).
- **Partitioning is a query-cost decision.** Aug 2024 taxi proof:
  2,979,183 rows; partitioned-by-month and by-day tables answered the
  same four questions identically (Q1 132 / 16,555; Q2 119,451 trips /
  $2,360,501.06). Pruning only helps if queries filter on the partition.
- **Credential vending is prefix-scoped.** Polaris only vends credentials
  for the table's own location, so files must be copied under the table
  prefix before `add_files` — the same least-privilege idea as per-agent
  memory policies (Labs 05/06).
- **Beware destructive setup cells.** Course notebooks contained setup
  code that dropped tables and wiped prefixes. Read setup code before
  running it; keep raw data under `raw/` untouched by exercises.
- **Small files are the next lesson, not yet proved here.** Many small
  objects make queries pay per-file metadata cost; compaction buys it
  back. That was the proposed MinIO lakehouse project (Dec 23) — a
  follow-on lab, honestly not in this repo yet.

## What was deliberately NOT pulled in

Polaris, Trino, Jupyter, Spark/Kafka, the taxi datasets, and AIStor
proprietary features (Memory mounts/vault, Tables REST catalog,
Object Lambda, OpenSharing). One image, one repo, patterns proved on
plain S3 APIs + real Iceberg files.

## Lessons from v3 (Dec 25, 2026)

- **Set `signature_version="s3v4"`.** boto3 otherwise signs presigned URLs
  with SigV2 against a custom endpoint. MinIO accepts them, so nothing looks
  wrong, but any check that edits `X-Amz-Signature` tests nothing.
- **Check-then-write is a race.** Reading the current version and comparing
  it before writing lets two writers both pass. MinIO's conditional PUT
  (If-Match on the ETag, If-None-Match: *) is atomic; Lab 18 shows both.
- **Default retention and explicit retention differ.** Under a GOVERNANCE
  default, setting COMPLIANCE for a shorter time is refused as an overwrite;
  write the record with `ObjectLockMode` and `ObjectLockRetainUntilDate` instead.
- **AIStor Free blocks version-specific deletes** (HTTP 405
  `XMinioPaidTierLicenseRequired`). Undo a delete by copying the version back.
- **minio/minio is gone from Docker Hub.** The Hub API answers "object not
  found" for `minio/minio` and `minio/mc` (checked Dec 25, 2026).

