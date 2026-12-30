# Review of minio-agentic-labs (Dec 25, 2026)

A candid review of the repository as it stood on `main` at `fb8283f`
(17 labs, 105 checks), read with a MinIO field-architect hiring panel in
mind, and what the `v3-extensive` branch changes.

Everything below was checked by running the code: `main` and v3 were both
run against a real MinIO server (`pgsty/minio:RELEASE.2026-08-04T00-00-00Z`)
and against moto.

## What already works

- **Honest scope.** Every lab says what it proves and what it doesn't, and
  names the AIStor feature it stands in for. Panels trust that.
- **One scenario.** CASE-1042 runs through every lab, so the story holds
  together in an interview.
- **Real MinIO, not only mocks.** `main` passes 105 checks on a real server.
- **A robust runner.** Failures are recorded, the run continues, the exit
  code is right, and there is a guard against the old-overlay regression.
- **LESSONS.md.** Real numbers from earlier work (15.7x snapshot vs CTAS,
  2,979,183 taxi rows) make it read like field experience, not a tutorial.
- **Lab 15 and Lab 13** answer the right questions (MCP, small files).

## Findings, ranked

| # | Finding | Why it matters to a panel | v3 |
|---|---|---|---|
| 1 | **Two copies have drifted apart.** GitHub has 17 labs and 105 checks. The deeper v2 (160 checks, unit tests, guide builder, Lab 07B) lives only in a zip; the changelog says it was not adopted. | The panel sees only GitHub, so the best work is invisible. | Merged: every lab and check from both, in one repo. |
| 2 | **Signed-link security was never really tested.** boto3 signs presigned URLs with legacy SigV2 unless `signature_version="s3v4"` is set. The tamper probe edits `X-Amz-Signature`, which a SigV2 URL doesn't have, so v2's edited-link and expiry checks were skipped even on real MinIO; Lab 00 only checked that the version ID appears in the URL string. | A security claim that never ran is the kind of thing a panel finds. | SigV4 everywhere; Lab 00 fetches the link with no keys; Lab 07B's tamper and expiry checks now pass on MinIO (403, 403). |
| 3 | **Lab 13's "measured" request counts were formulas** (`1 + len(keys)`, a literal `2`). | "Measured, not asserted" was not true. | Counted from real client calls with `CountingClient`. |
| 4 | **Least privilege was only simulated.** Labs 05-06 evaluate policies in Python; the server never refused anything. `make_policies.py` printed commands nobody ran. | IAM and STS are core to the MinIO pitch for agents. | Lab 19: the same policies sent to MinIO STS as session policies; the server's decision matches the Python model on all 12 cells and refuses four injection attempts. |
| 5 | **MinIO's differentiating features were missing.** Everything ran on generic S3 calls any store supports. | A field architect is hired to sell what MinIO does well. | Labs 16-21: notifications, Object Lock, conditional writes, STS, RAG index, model registry. |
| 6 | **Lab 04's one-writer check is check-then-write.** Two writers that read at the same moment both pass and one update is lost. | Agents run concurrently; this is a real bug class. | Lab 18 reproduces the lost update every run, then fixes it with If-Match and If-None-Match. Lab 04 is left as the "before". |
| 7 | **Lab 14's "agent" was one completion and a keyword check.** | "LLM agent" oversells it. | The same case now runs as a tool loop over the Lab 15 MCP tools with a version-pinned citation. The real-model path is unchanged. |
| 8 | **Lab 15 hard-coded MCP version 2024-11-05, never tested `--serve`, and never met a real client.** | Interop is the point of MCP. | Version negotiation, a subprocess round trip over stdio, and an interop check with the official MCP Python SDK (negotiated 2025-11-25). |
| 9 | **AIStor Free would break two labs.** AIStor Free refuses version-specific deletes with HTTP 405 `XMinioPaidTierLicenseRequired`; Labs 00 and 03 undo a delete that way. Without a license AIStor blocks all S3 calls. | MinIO will ask whether you ran AIStor. | Paid-tier refusals become a named skip with a portable fallback (copy the version back). `docs/AISTOR.md` has the license steps. |
| 10 | **No CI, and README numbers drifted** (82, 98, 105 in one file). | Hand-written counts read as unverified. | GitHub Actions runs tests on moto and the full suite on a real MinIO container; the guide is built from `results.json`. |
| 11 | **`pgsty/minio:latest` was unpinned.** | A rebuild can change behaviour under you. | Pinned to `RELEASE.2026-08-04T00-00-00Z`, overridable in `.env`. |
| 12 | **Some stub numbers are true by construction** (Lab 01's cold run is 4 steps because the stub has 4 facts). | A sharp panelist will notice. | Kept, and framed as contract tests in the README. Lab 12 and Lab 20 measure retrieval on labeled data. |

## How it reads to a MinIO panel now

- **Opening line:** "24 labs, 255 checks on a real MinIO server, each mapped
  to a customer use case and the AIStor feature it stands in for."
- **Best demos:** Lab 17 (WORM audit trail for an agent that moves money),
  Lab 18 (a race I found in my own code and fixed with conditional writes),
  Lab 19 (a prompt-injected agent refused by the server, not the prompt).
- **Questions to prepare without a lab:** erasure coding and healing,
  multi-node and Kubernetes operator, site replication, KES encryption,
  warp benchmarks, AIStor Tables, Memory, PromptObject and AIHub.

## What is still open

See `docs/USE-CASES.md` for the gaps: replication, KMS encryption,
tiering, AIStor-only features, scale-out and observability.
