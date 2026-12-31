# MinIO Agentic Labs v3

![labs](https://github.com/gjoby/minio-agentic-labs/actions/workflows/ci.yml/badge.svg)

Runnable labs that prove each module of the AIStor agentic course, plus six
use-case labs on the MinIO features customers buy for AI agents. Everything
runs on one MinIO container with Python, boto3 and the MinIO SDK.

**Verified Dec 31, 2026 (v3.2): 256 checks across 24 labs on a real MinIO
server** (`pgsty/minio:RELEASE.2026-08-04T00-00-00Z`), plus one DuckDB check
that is skipped where DuckDB can't download its httpfs extension (it runs in
GitHub CI, for 257), and 54 pytest tests. The run is saved in
[`docs/results-minio-2026-12-31.json`](docs/results-minio-2026-12-31.json).
CI repeats the run on every push.

One scenario throughout: an investigator agent works payment-dispute case
CASE-1042, and a reviewer agent checks its work.

## Start here

| If you want | Read |
|---|---|
| The guide, lab by lab | [`index.html`](index.html), built from a real run |
| Which customer problem each lab answers | [`docs/USE-CASES.md`](docs/USE-CASES.md) |
| What was weak and what v3 fixed | [`docs/REVIEW.md`](docs/REVIEW.md) |
| Running on AIStor instead of community MinIO | [`docs/AISTOR.md`](docs/AISTOR.md) |
| Server setup, as an ordinary user | [`HETZNER-GITHUB.md`](HETZNER-GITHUB.md) |
| Lessons from the first MinIO and Iceberg lab | [`LESSONS.md`](LESSONS.md) |

## Run

On any Linux host with Docker (the Hetzner server included), as your own user in the `docker` group:

```bash
bash scripts/setup-hetzner.sh          # .env with a random password, MinIO, venv, every lab
bash scripts/setup-hetzner.sh --test   # the same, plus pytest against MinIO
```

By hand:

```bash
cp .env.example .env && chmod 600 .env  # set your own password
docker compose up -d                    # one image, loopback only
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-extras.txt  # or requirements.txt for the core labs
export MINIO_ACCESS_KEY=<user from .env> MINIO_SECRET_KEY=<password from .env>
python3 run_all.py --json results.json  # fresh bucket, exit 1 on any failure
python3 run_all.py --only 16,17,18      # some labs
python3 labs/lab17_immutable_audit.py   # one lab
python3 run_all.py --list               # labs, course videos, AIStor features
```

No Docker? The same code runs against moto's S3 server:

```bash
python3 run_all.py --moto
python3 -m pytest tests -q              # 54 tests on moto
LABS_LIVE=1 python3 -m pytest tests -q  # the same tests against MinIO
```

On moto, checks that need a real server (signatures, notifications, STS
enforcement, compliance retention) are reported as named skips, never as
passes.

## Labs

| Lab | Course module or use case | Proves | Checks on MinIO |
|---|---|---|---|
| 00 | Foundations | Versioning first, HEAD metadata, delete-marker undo, a SigV4 link to one version | 13 |
| 01 | 01 Agentic design | Amnesia tax over 5 cases, pointer-only state, Evolution of a procedure | 10 |
| 02 | 02 Data and memory | Route by shape, read counts both ways, secret scanner | 11 |
| 03 | 03 Objects | Replay, undo, rollback, ranged reads, citation gate, queue dedupe, lifecycle | 22 |
| 04 | 04 Tables | Snapshot pin and reviewer diff, schema guard, one writer (see 18 for its race) | 13 |
| 04B | 04 Tables | Real Iceberg on MinIO: snapshots, time travel, schema evolution | 10 |
| 05 | 05-06 Memory | Workspace and lifetime, 8 escape paths refused, least-privilege policy | 13 |
| 06 | 05-06 Memory | Identity and modes, EROFS refusals, closed notes only | 12 |
| 07 | 07-08 Versions | Safe session file, run history, hashed handoff, tamper check | 10 |
| 07B | 07-08 Versions | Presigned link to one version; edited and expired links refused | 6 |
| 08 | 07-08 Search | Scoped search, regex guard, metadata-first search, biography | 12 |
| 09 | 09-10 Tools | Budgets that survive restarts, caps, clean stop on outage | 12 |
| 10 | 09-10 Tools | Harness clock, version-at-clock reads, repeat guard, citation gate | 12 |
| 11 | 11 Prompts | Closed-list recall, fence that can't be closed, cache prefix, policy updates | 14 |
| 12 | Capstone | Labeled recall eval, warm start over 3 cases | 6 |
| 13 | Small files | Compaction: 121 counted requests down to 2, same rows and checksum | 9 |
| 14 | LLM agent | Real model or stub, plus a tool loop over the Lab 15 MCP tools | 8 |
| 15 | MCP tools | Version negotiation, citation gate, stdio subprocess, official SDK interop | 14 |
| **16** | **Event-driven agents** | Real bucket notifications, a probe-confirmed live stream, version-exact reads, once-per-version claims | 7 |
| **17** | **Immutable audit trail** | Object Lock governance and compliance, legal hold, hash chain | 11 |
| **18** | **Multi-agent coordination** | A forced lost update, then If-Match and If-None-Match: 8 writers, 0 lost | 6 |
| **19** | **Least privilege via STS** | Lab 06 policies enforced by MinIO; 4 injection attempts refused | 8 |
| **20** | **RAG knowledge base** | Parquet index in MinIO, versioned citations, access filter, re-index one doc, DuckDB over s3:// | 10 |
| **21** | **Model registry** | Multipart with SHA-256, model cards, CAS aliases, digest-checked loads | 8 |

## Honest scope

- The labs prove patterns with MinIO and S3 APIs and, in Lab 04B, real
  Iceberg. They do not use AIStor proprietary features (Memory mounts, the
  Tables REST catalog, PromptObject, AIHub, OpenSharing); each lab's
  `META["aistor"]` names the feature it stands in for.
- The model is a deterministic stub unless you set a key for Lab 14, so the
  numbers are reproducible. Where a number is true by construction (Lab 01's
  cold run has 4 steps because the stub has 4 facts), the check is a contract
  test of the storage pattern, not a claim about a model. Labs 12 and 20
  measure retrieval on labeled data.
- Lab 16 uses MinIO's ListenBucketNotification, which is in-memory; durable
  delivery needs a configured target with a queue directory.
- Lab 20 skips its DuckDB step where DuckDB's httpfs extension can't be
  downloaded.

## Cleaning up old runs

Each run makes a fresh `agent-labs-<timestamp>` bucket and a locked
`-audit` bucket for Lab 17, about 38 MB per run. On a small server:

```bash
python3 tools/cleanup_buckets.py                           # dry run: lists what would go
python3 tools/cleanup_buckets.py --yes                     # keep the newest 2 runs
python3 tools/cleanup_buckets.py --yes --bypass-governance # also clear Lab 17's governance locks
```

It only touches buckets named `agent-labs-<digits>` (with `-audit` or
`test-`), never anything else. A COMPLIANCE-locked record can't be deleted by
anyone until its date passes (two minutes in Lab 17), so that bucket is kept
and the next run of the tool removes it.

## Repo layout

```
common.py                 client (SigV4), moto server, version helpers, Proof, paid-tier detection
run_all.py                runner: --moto, --only, --json, --list; guards against missing labs
labs/                     one file per lab, each with META and run()
tests/                    every lab end to end, plus unit tests of the guards
tools/build_guide.py      builds index.html from META, docs/use_cases.json and results.json
tools/make_policies.py    writes per-agent policies and prints mc commands for long-lived users
tools/cleanup_buckets.py  removes old lab-run buckets, dry run by default
scripts/setup-hetzner.sh  one-command setup and run
docs/                     review, use cases, AIStor notes, the verified run
.github/workflows/ci.yml  moto tests and a full run on a MinIO container
```
