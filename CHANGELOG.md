# Changelog

## v3.2 (Dec 31, 2026)

The v3.1 fixes, applied to the public repo, plus a non-root server guide.

- Brings in v3.1: `tools/cleanup_buckets.py` with its tests, and Lab 16's
  probe-based readiness check (see v3.1 below).
- `HETZNER-GITHUB.md` is rewritten for an ordinary user in the `docker` group
  (`YOUR-USER@YOUR-SERVER`, repo in the home folder) instead of `root@` and
  `/opt`, and no longer names a `v3-extensive` branch.
- `scripts/setup-hetzner.sh` no longer runs `apt-get` itself: it checks Docker
  access and tells you the one `sudo` command if `python3-venv` is missing.
- The guide's server section (`tools/build_guide.py`, `index.html`) matches.
- Verified Dec 31 as a non-root user: 256 checks on MinIO plus the DuckDB
  skip, 54 tests on MinIO and on moto.

## v3.1 (Dec 26, 2026)

Fixes from the second review. 257 checks across 24 labs on MinIO in CI
(256 plus one DuckDB skip where its extension can't download), 54 tests.

- **Hetzner steps** pointed at branch `v3-extensive`, which was never on
  GitHub; they now use `main` and say how to try a fix branch.
- **`tools/cleanup_buckets.py`**: removes old `agent-labs-*` buckets, keeps
  the newest runs, dry run by default, respects Object Lock (COMPLIANCE is
  kept until its date; GOVERNANCE and legal holds only with
  `--bypass-governance`). Three tests cover the name pattern, the keep rule
  and emptying a versioned bucket.
- **Lab 16** no longer sleeps 1.5 s before writing: it writes probe objects
  until one comes back as an event, so a slow server can't make it miss the
  real events. One new check.
- **Counts** in the README, Hetzner steps and guide now match CI (v3 said
  255 with 1 skip; CI showed 256 with none).

## v3 (Dec 25, 2026)

**255 checks across 24 labs on a real MinIO server, 51 tests**, up from 105
checks across 17 labs and 16 tests. Verified with `pgsty/minio:RELEASE.2026-08-04T00-00-00Z`
in Docker, by `scripts/setup-hetzner.sh --test`, and on moto.

### One repo again
- The deeper v2 labs (01-12, 04B, new 07B), its unit tests, guide builder and
  policy tool now live here, merged with Labs 00, 13, 14 and 15 from `main`.
  Every claim checked on `main` is still checked; v2 reworded some check names.

### Fixes
- **Presigned links are SigV4.** Without `signature_version="s3v4"`, boto3
  signed links with legacy SigV2, so v2's edited-link and expiry checks were
  skipped even on MinIO and Lab 00 only checked the URL string. Lab 07B now
  shows 403 for a tampered and an expired link; Lab 00 fetches its link with
  no keys and shows 403 without a signature.
- **Lab 13 counts real requests** through `CountingClient` instead of a formula.
- **Lab 15** negotiates the MCP protocol version (was hard-coded 2024-11-05),
  returns the version it read, refuses citations of unread versions, and is
  tested as a real stdio subprocess and with the official MCP Python SDK.
- **Lab 14** also runs the case as a tool loop over the Lab 15 tools.
- **AIStor Free**: a 405 `XMinioPaidTierLicenseRequired` (version-specific
  delete) becomes a named skip with a portable fallback in Labs 00, 03, 17.
- STS clients sign with plain SigV4 (the S3 setting broke AssumeRole).
- `pgsty/minio` pinned; compose healthcheck added.

### New use-case labs
- **16 Event-driven agents**: MinIO bucket notifications via minio-py.
- **17 Immutable audit trail**: Object Lock governance, compliance, legal hold, hash chain.
- **18 Multi-agent coordination**: reproduces Lab 04's lost update, fixes it with If-Match / If-None-Match.
- **19 Least privilege via STS**: Lab 06 policies enforced by MinIO, compared cell by cell with the Python model.
- **20 RAG knowledge base**: Parquet index in MinIO, versioned citations, access filter, incremental re-index.
- **21 Model registry**: multipart with SHA-256 checksums, model cards, CAS aliases, digest-checked loads.

### Tooling and docs
- CI: tests on moto and a full run on a MinIO container, results and guide uploaded.
- `scripts/setup-hetzner.sh`, `Makefile`, `requirements-extras.txt`.
- `docs/REVIEW.md` (ranked review), `docs/USE-CASES.md`, `docs/AISTOR.md`,
  and the verified run in `docs/results-minio-2026-12-25.json`.
- `index.html` is built from that run and includes the use-case review.

## Regression fix (Dec 25, 2026)

- The copy pushed to GitHub (3bea572) ran only 12 labs / 63 checks:
  an overlay from an older folder replaced the merged runner and
  Lab 03/11 fixes, dropping Labs 00/04B/13/14/15 from the run.
  This zip restores the full 17-lab runner (105 checks with Iceberg,
  98 + 1 skipped without), key+version queue dedupe, and the
  recalled-memory fence-escape check. Runner now asserts 17 labs.
  Before committing the overlay, `python3 run_all.py --list` must
  show 17 labs.

## Expansion labs 13-15 (Dec 25, 2026)

- Lab 13 small-files compaction measured: 120 tiny event objects,
  read = 121 requests; compact to one NDJSON + manifest pointer,
  read = 2 requests; rows/checksum/total identical, originals kept.
  Proves the LESSONS.md small-files lesson that was marked unproved.
- Lab 14 real LLM agent: ANTHROPIC_API_KEY or OPENAI_API_KEY in env
  (stdlib HTTPS, no SDK) or deterministic stub fallback; same recall
  -> fence -> decide -> finding + memory contract; key scanned absent
  from bucket. Stub path is what moto/CI verifies.
- Lab 15 MCP tools: minimal JSON-RPC stdio MCP server
  (initialize/tools/list/tools/call) exposing search_memory,
  read_evidence, write_finding with Lab 09/10 guardrails inside the
  tools. Hand-rolled, no SDK; production would use the official SDK.
- Totals: 82 existing checks kept; +23 = 105 with Iceberg lab,
  98 without. Delivery is git workflow (Mac commit/push, Hetzner
  pull) -- see UPDATE section in HETZNER-GITHUB.md.

## v2-merged (Dec 24, 2026)

Feedback from the uploaded v2 guide incorporated into our v1 labs, plus
lessons (not the stack) from the first MinIO / S3 / Iceberg lab.
**One repo, one image on Hetzner** (`pgsty/minio:latest`, loopback).

- New Lab 00 foundations: versioning-first setup, HEAD metadata,
  delete-marker undo, presigned pinned version, Iceberg snapshot-as-
  pointer miniature. LESSONS.md records the setup/S3/Iceberg lessons
  (deleted official images, path-style, catalog vs storage, 15.7x
  snapshot lesson, credential-vending prefix, destructive setup cells).
- New Lab 04B (optional): real Apache Iceberg on the same bucket via
  pyiceberg; skips cleanly if not installed.
- Fixes from v2 feedback: queue dedupe by key+version (was version
  alone); recalled-memory fence escaping (a note could close its own
  fence); runner records failures, keeps going, exits 1, and gained
  --only/--list/--json (v1 stopped at first failure, always exited 0).
- docker-compose: single pgsty/minio image (MINIO_IMAGE override),
  .env.example added; requirements-iceberg.txt added.
- Not adopted: the v2 guide's larger check counts and extra labs beyond
  00/04B — this merge keeps every v1 lab and adds the foundation layer.
  Honest scope unchanged: patterns on plain S3 APIs + real Iceberg
  files; no AIStor proprietary features claimed.
