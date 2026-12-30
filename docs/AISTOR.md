# Running the labs on AIStor

The labs default to community MinIO (the maintained `pgsty/minio` rebuild).
They also run on AIStor with two things to know first. This page records
what MinIO's own license documentation says; the labs were not run against
AIStor in this session.

## License

- AIStor releases from `RELEASE.2025-12-20T04-58-37Z` onward start without a
  license, but run in offline mode: every S3 call is refused until a license
  is installed. The log says "No valid license found, running in offline mode."
- AIStor Free is for single-node deployments. Get the license key from
  SUBNET (Deployments, License Key, Download `minio.license`), then install it
  with `mc license update ALIAS /path/to/minio.license`, or place it at
  `/opt/minio/minio.license` and restart. Check with `mc license info ALIAS`.

## What AIStor Free refuses

MinIO's license page lists features not included in Free, among them
version-specific object deletion, replication, tiering and lifecycle
transitions, and encryption at rest. Those calls return HTTP 405
`XMinioPaidTierLicenseRequired`.

How the labs handle it:

- **Labs 00 and 03** undo a delete by removing the delete marker, which is a
  version-specific delete. On AIStor Free they report a named skip and undo
  the delete by copying the last version back instead.
- **Lab 17** reports a named skip for the governance-bypass delete.
- Every other lab uses features that Free includes.

## Running

```bash
# in .env
MINIO_IMAGE=<the AIStor image and tag from MinIO's download page>
LABS_BACKEND=aistor
```

Then `docker compose up -d`, install the license, and run
`python3 run_all.py --json` as usual.
