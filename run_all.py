"""Run every lab in order against MinIO (default) or a local moto server (--moto).

  python3 run_all.py                    # needs MinIO on 127.0.0.1:9000 (docker compose up -d)
  python3 run_all.py --moto             # no server: moto's S3 server on a free loopback port
  python3 run_all.py --only 03,04b,12   # pick labs by id
  python3 run_all.py --json results.json
  python3 run_all.py --list             # show the labs, their course video and AIStor feature

Every lab gets the same fresh bucket for this run. A failing lab is recorded
and the run continues; the exit code is 1 if any lab failed. Labs 04B and 20
need requirements-extras.txt (16 needs the minio package) and are skipped,
with a note, if that isn't installed.
"""
import argparse, importlib, json, os, sys, time, traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

LABS = [
    "lab00_foundations",
    "lab01_amnesia_tax", "lab02_data_shapes", "lab03_objects",
    "lab04_tables", "lab04b_iceberg_tables",
    "lab05_memory_workspace", "lab06_memory_identity",
    "lab07_versions_handoff", "lab07b_share_pinned", "lab08_search_biography",
    "lab09_tools_budgets", "lab10_tools_evidence",
    "lab11_prompts_recall", "capstone_eval",
    "lab13_small_files_compaction", "lab14_llm_agent", "lab15_mcp_tools",
    # v3 use-case labs: features a MinIO field architect sells
    "lab16_event_driven_agents", "lab17_immutable_audit", "lab18_multi_agent_coordination",
    "lab19_least_privilege_sts", "lab20_rag_knowledge_base", "lab21_model_registry",
]

# Regression guard: an overlay from an older folder once replaced this runner
# with a 12-lab version (Dec 25, 2026). Fail loudly if labs go missing.
assert len(LABS) == 24, f"expected 24 labs, runner has {len(LABS)} -- wrong or old overlay"


def load():
    return [importlib.import_module(f"labs.{name}") for name in LABS]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--moto", action="store_true", help="run against a local moto S3 server")
    ap.add_argument("--only", help="comma-separated lab ids, e.g. 01,04b,12")
    ap.add_argument("--json", help="write a results file (default: results.json)", nargs="?",
                    const="results.json")
    ap.add_argument("--list", action="store_true", help="list labs and exit")
    args = ap.parse_args(argv)

    from common import backend_name, client_from_env, endpoint, start_moto_server, wait_for_endpoint
    modules = load()
    if args.list:
        for m in modules:
            print(f"{m.META['id']:>4}  {m.META['title']:44s} {m.META['video']:28s} {m.META['aistor'][:60]}")
        return 0
    if args.only:
        wanted = {x.strip().upper().lstrip("0") or "0" for x in args.only.split(",")}
        modules = [m for m in modules if m.META["id"].upper().lstrip("0") in wanted]

    server = start_moto_server() if args.moto else None
    try:
        if server is None:
            wait_for_endpoint()
        print(f"Backend: {backend_name()} at {endpoint()}"
              + ("  (S3 stand-in, not MinIO; same boto3 calls)" if server else "") + "\n")
        s3 = client_from_env()
        bucket = f"agent-labs-{int(time.time())}"
        results = []
        for m in modules:
            meta = m.META
            print(f"=== Lab {meta['id']}: {meta['title']}  [{meta['video']} | {meta['deck']}]")
            if getattr(m, "available", lambda: True)() is False:
                print("  [SKIP] optional lab: pip install -r requirements-extras.txt to run it\n")
                results.append({"id": meta["id"], "title": meta["title"], "status": "skipped",
                                "reason": "optional dependencies not installed"})
                continue
            t0 = time.time()
            try:
                r = m.run(s3, bucket=bucket)
                status = "passed"
            except Exception as e:                 # record, then keep going
                traceback.print_exc(limit=2)
                r = {"passed": 0, "total": 0, "error": f"{type(e).__name__}: {e}"}
                status = "failed"
            r.update({"id": meta["id"], "title": meta["title"], "status": status,
                      "seconds": round(time.time() - t0, 2), "aistor": meta["aistor"]})
            results.append(r)
            print()
    finally:
        if server is not None:
            server.stop()

    ran = [r for r in results if r["status"] != "skipped"]
    failed = [r for r in results if r["status"] == "failed"]
    checks = sum(r.get("passed", 0) for r in ran)
    skips = sum(len(r.get("skipped", [])) for r in ran)
    print(f"Bucket used: {bucket}\n")
    print(f"{'Lab':>4}  {'Result':8s} {'Checks':>7}  Title")
    for r in results:
        c = f"{r.get('passed', 0)}/{r.get('total', 0)}" if r["status"] != "skipped" else "-"
        print(f"{r['id']:>4}  {r['status']:8s} {c:>7}  {r['title']}")
    print(f"\nALL LABS: {checks} checks passed across {len(ran) - len(failed)} of {len(ran)} labs"
          + (f"; {skips} checks skipped by this backend" if skips else "")
          + (f"; {len(results) - len(ran)} lab(s) skipped" if len(results) > len(ran) else ""))
    if args.json:
        with open(args.json, "w") as f:
            json.dump({"backend": backend_name(), "bucket": bucket, "checks_passed": checks,
                       "labs": results}, f, indent=2, default=str)
        print(f"Results written to {args.json}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
