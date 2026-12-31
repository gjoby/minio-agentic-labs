"""Remove the buckets that old lab runs leave behind.

Every `run_all.py` run makes `agent-labs-<timestamp>` and, for Lab 17, a
locked `agent-labs-<timestamp>-audit` bucket. On a small server they add up
(about 38 MB per run, Dec 26, 2026). This tool lists them and removes old runs.

  python3 tools/cleanup_buckets.py                  # dry run: what would go, nothing deleted
  python3 tools/cleanup_buckets.py --yes            # delete all but the newest 2 runs
  python3 tools/cleanup_buckets.py --yes --keep 0   # delete every lab run
  python3 tools/cleanup_buckets.py --yes --bypass-governance   # also clear Lab 17's governance locks

Only buckets named exactly `agent-labs-<digits>`, `agent-labs-<digits>-audit` or
`agent-labs-test-<digits>` are touched; anything else on the server is left alone.
Object Lock is respected: a COMPLIANCE-locked version can't be deleted by anyone
until its date passes (Lab 17 uses two minutes), so that bucket is reported and
kept, and the next run of this tool removes it. GOVERNANCE locks and legal holds
are only cleared with --bypass-governance, which needs a caller allowed to bypass
(the root user on community MinIO). On AIStor Free, version-specific deletes are a
paid feature, so buckets with versions are reported and kept there.
"""
import argparse, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import client_from_env, error_code, is_paid_tier_refusal

PATTERN = re.compile(r"^agent-labs-(?:test-)?(\d+)(-audit)?$")


def lab_runs(s3):
    """{run_timestamp: [bucket, ...]}, for lab buckets only."""
    runs = {}
    for b in s3.list_buckets().get("Buckets", []):
        m = PATTERN.match(b["Name"])
        if m:
            runs.setdefault(int(m.group(1)), []).append(b["Name"])
    return runs


def _versions(s3, bucket):
    out, kw = [], {"Bucket": bucket}
    while True:
        r = s3.list_object_versions(**kw)
        out += [{"Key": v["Key"], "VersionId": v["VersionId"]}
                for v in r.get("Versions", []) + r.get("DeleteMarkers", [])]
        if not r.get("IsTruncated"):
            return out
        kw.update(KeyMarker=r["NextKeyMarker"], VersionIdMarker=r.get("NextVersionIdMarker"))


def _locked(s3, bucket):
    try:
        cfg = s3.get_object_lock_configuration(Bucket=bucket)["ObjectLockConfiguration"]
        return cfg.get("ObjectLockEnabled") == "Enabled"
    except Exception:
        return False


def empty_and_delete(s3, bucket, bypass=False):
    """Returns (deleted: bool, note: str)."""
    objs = _versions(s3, bucket)
    locked = _locked(s3, bucket)
    if locked and bypass:
        for o in objs:
            try:
                hold = s3.get_object_legal_hold(Bucket=bucket, **o)["LegalHold"]["Status"]
            except Exception:
                hold = "OFF"
            if hold == "ON":
                s3.put_object_legal_hold(Bucket=bucket, LegalHold={"Status": "OFF"}, **o)
    kept = []
    for i in range(0, len(objs), 1000):
        kw = {"Bucket": bucket, "Delete": {"Objects": objs[i:i + 1000], "Quiet": True}}
        if locked and bypass:
            kw["BypassGovernanceRetention"] = True
        try:
            r = s3.delete_objects(**kw)
        except s3.exceptions.ClientError as e:
            if is_paid_tier_refusal(e):
                return False, "kept: AIStor Free refuses version-specific deletes"
            raise
        kept += r.get("Errors", [])
    if kept:
        codes = sorted({e.get("Code", "?") for e in kept})
        why = ("locked: COMPLIANCE retention, or GOVERNANCE without --bypass-governance"
               if locked else "delete refused")
        return False, f"kept: {len(kept)} version(s) {why} ({', '.join(codes)}); run again later"
    s3.delete_bucket(Bucket=bucket)
    return True, f"deleted ({len(objs)} versions)"


def plan(runs, keep):
    newest_first = sorted(runs, reverse=True)
    return [b for ts in newest_first[keep:] for b in sorted(runs[ts])]


def main(argv=None, s3=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--yes", action="store_true", help="really delete (default is a dry run)")
    ap.add_argument("--keep", type=int, default=2, help="newest runs to keep (default 2)")
    ap.add_argument("--bypass-governance", action="store_true",
                    help="clear GOVERNANCE locks and legal holds on Lab 17 audit buckets")
    a = ap.parse_args(argv)
    if a.keep < 0:
        ap.error("--keep must be 0 or more")
    s3 = s3 or client_from_env()
    runs = lab_runs(s3)
    doomed = plan(runs, a.keep)
    print(f"{len(runs)} lab run(s) found, keeping the newest {min(a.keep, len(runs))}; "
          f"{len(doomed)} bucket(s) to remove.")
    results = {}
    for b in doomed:
        if not a.yes:
            print(f"  would remove {b}")
            continue
        ok, note = empty_and_delete(s3, b, bypass=a.bypass_governance)
        results[b] = ok
        print(f"  {b}: {note}")
    if not a.yes and doomed:
        print("Dry run: nothing was deleted. Add --yes to remove them.")
    return results


if __name__ == "__main__":
    main()
