# Hetzner + GitHub instructions — MinIO Agentic Labs

Step by step, in order. Two machines:

- **Your Mac** (Intel, no Docker): where the zip is downloaded and where you
  push to GitHub. Python here only via `uv` if you want the `--moto` route.
- **Hetzner `YOUR-SERVER`** (Ubuntu, Docker + Compose
  already installed): where MinIO and the labs actually run.

One repo, **ONE image** on Hetzner: `pgsty/minio:latest` (the community
rebuild proven in the Iceberg lab; official community images were
deleted — see LESSONS.md). No Polaris/Trino/Jupyter containers.
MinIO stays **loopback-only** on the server (`127.0.0.1:9000` API,
`127.0.0.1:9001` console). Nothing is opened to the internet. You reach the
console from your Mac through an SSH tunnel only.

---

## UPDATE (v3, 24 labs) — branch, one-command setup

v3 arrives as the `v3-extensive` branch on GitHub, not a zip. On **Hetzner**:

```bash
ssh root@YOUR-SERVER
cd /opt/repo-check && git fetch origin && git checkout v3-extensive && git pull
cp /opt/minio-agentic-labs/.env . 2>/dev/null; chmod 600 .env   # reuse your password, or let the script make one
docker compose down && docker compose up -d                     # picks up the pinned image and healthcheck
bash scripts/setup-hetzner.sh --test
```

Expect **255 checks passed across 24 labs**, 1 skipped only if DuckDB can't
download its httpfs extension, then **51 passed** from pytest. The run writes
`results.json` and rebuilds `index.html`. On GitHub, the pull request runs the
same suite on a MinIO container before you merge.

---

## UPDATE (Labs 13-15) — git workflow, no zip needed on the server

The repo already exists (`gjoby/minio-agentic-labs`, private) and
Hetzner already pulls it (`/opt/repo-check`, `github-minio` SSH alias).
Deliver this expansion through git:

**Mac** — download the new zip, overlay it on your existing repo
(the zip has no `.env`, so nothing secret is overwritten), commit, push:

```bash
cd ~/Downloads/minio-agentic-labs
python3 -m zipfile -e ~/Downloads/minio-agentic-labs.zip .
python3 run_all.py --list   # MUST list 17 labs (00,01..04,04b,05..15) before committing
git status --short          # expect edited run_all.py/docs + labs 13-15; if --list shows 12, stop: wrong/old overlay
git add -A
git commit -m "Labs 13-15: compaction measured, LLM agent, MCP tools"
git push
```

**Hetzner** — pull and run from the clone:

```bash
ssh root@YOUR-SERVER
cd /opt/repo-check && git pull
cp /opt/minio-agentic-labs/.env . && chmod 600 .env   # reuse password
docker compose up -d
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-iceberg.txt
set -a; source .env; set +a
MINIO_ENDPOINT=http://127.0.0.1:9000 MINIO_ACCESS_KEY=$MINIO_ROOT_USER MINIO_SECRET_KEY=$MINIO_ROOT_PASSWORD .venv/bin/python run_all.py
```

Expect **105 checks passed across 17 labs** (82 before + 23 new).
Lab 14 uses the stub unless you add `ANTHROPIC_API_KEY=` or
`OPENAI_API_KEY=` to the server `.env` (never commit it).
Optional MCP server: `.venv/bin/python labs/lab15_mcp_tools.py --serve`
(same env vars; speaks JSON-RPC on stdin/stdout for an MCP client).

---

## Part A — Copy the zip from your Mac to Hetzner

On your **Mac**, in Terminal:

```bash
# 1. Go to where the zip was downloaded (adjust if it is elsewhere)
cd ~/Downloads
ls -l minio-agentic-labs.zip

# 2. Copy exactly this one file to the server (no folder sweeps)
scp minio-agentic-labs.zip root@YOUR-SERVER:/opt/

# 3. Log in to the server
ssh root@YOUR-SERVER
```

If SSH complains the host key changed (recycled IP), clear only that entry
on the Mac and retry:

```bash
ssh-keygen -R YOUR-SERVER
ssh root@YOUR-SERVER
```

## Part B — Unpack and start MinIO on Hetzner

On the **server**:

```bash
# 4. Unpack (unzip is not installed on this server; python3 does it)
mkdir -p /opt/minio-agentic-labs
cd /opt/minio-agentic-labs
python3 -m zipfile -e /opt/minio-agentic-labs.zip .
ls

# 5. Set your own MinIO password (never commit this file; .gitignore covers it)
cat > .env <<'EOF'
MINIO_ROOT_USER=minioadmin
MINIO_ROOT_PASSWORD=CHANGE-ME-to-a-long-random-password
EOF
chmod 600 .env

# 6. Start MinIO (loopback only — see docker-compose.yml ports)
docker compose up -d
docker compose ps

# 7. Confirm it answers on loopback
curl -s http://127.0.0.1:9000/minio/health/live && echo " MinIO OK"
```

Expected: `docker compose ps` shows the `minio` container `Up`, ports
`127.0.0.1:9000->9000` and `127.0.0.1:9001->9001`, and the curl prints
`MinIO OK`.

## Part C — Run the labs on Hetzner

Still on the **server**:

```bash
# 8. Python environment (venv keeps it off the system Python)
cd /opt/minio-agentic-labs
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 9. Point the labs at MinIO with the same password as .env
export MINIO_ENDPOINT=http://127.0.0.1:9000
export MINIO_ACCESS_KEY=minioadmin
export MINIO_SECRET_KEY=CHANGE-ME-to-a-long-random-password   # same value as .env

# 10. Run all 17 labs (fresh bucket per run, safe to re-run)
python3 run_all.py

# 11. Or one lab at a time, and the test suite
python3 labs/lab03_objects.py
python3 -m pytest tests/ -q
```

Expected final line: `ALL LABS: 105 checks passed across 17 labs` (98 across 16 + 1 skipped if pyiceberg not installed).
Each lab prints `[PASS]` lines; any failure stops with the lab and check name.

No-server fallback (Mac or server): `python3 run_all.py --moto` runs the
same boto3 code against moto's S3 stand-in. That proves the code paths,
not MinIO itself — the Hetzner run above is the real-MinIO proof.

## Part D — See the MinIO console from your Mac (optional)

On your **Mac**, open a tunnel and leave that terminal open:

```bash
ssh -L 9001:127.0.0.1:9001 root@YOUR-SERVER
```

Then browse to `http://127.0.0.1:9001` and log in with the user/password
from `.env`. You should see the `agent-labs-<timestamp>` bucket the run
created. Close the tunnel with Ctrl-C / `exit` when done. Do not open
9000/9001 in any firewall.

## Part E — Stop MinIO when done

On the **server**:

```bash
cd /opt/minio-agentic-labs
docker compose down        # stops MinIO, keeps the data volume
# docker compose down -v   # only if you want to delete all lab data too
```

---

## Part F — Put it on GitHub as a private repo (gjoby)

Do this from your **Mac** (your Mac SSH key is already registered with
GitHub as `gjoby`). Push code and docs only — **no secrets**: `.env`,
`.venv/`, and caches are in `.gitignore`; the MinIO password never leaves
the server.

```bash
# 1. Unpack a clean copy on the Mac
cd ~/Desktop/Projects        # or wherever you keep projects
mkdir -p minio-agentic-labs
cd minio-agentic-labs
python3 -m zipfile -e ~/Downloads/minio-agentic-labs.zip .
ls

# 2. Check nothing secret is present before the first commit
ls -a                        # there must be NO .env here
grep -RInE "MINIO_SECRET_KEY=|MINIO_ROOT_PASSWORD=|api[_-]?key" . \
  --exclude=HETZNER-GITHUB.md --exclude=README.md --exclude=index.html \
  || echo "clean: no secret values found"
```

The only password-looking strings in the code are the community MinIO
local-dev defaults (`minioadmin`) in `common.py` / `docker-compose.yml`
fallbacks — those are public defaults, not your password. Your real
password lives only in `/opt/minio-agentic-labs/.env` on the server.

```bash
# 3. Initialise and make the first commit (selective add, then verify)
git init
git add README.md HETZNER-GITHUB.md index.html common.py run_all.py \
        requirements.txt docker-compose.yml .gitignore labs tests
git status                   # read this: no .env, no .venv, no __pycache__
git commit -m "MinIO agentic labs: 12 runnable labs proving each module concept"
```

```bash
# 4. Create the PRIVATE repo on GitHub first (browser):
#    github.com -> New repository -> name: minio-agentic-labs
#    -> Private -> do NOT add README/.gitignore/license -> Create
#    Then connect and push over SSH:
git remote add origin git@github.com:gjoby/minio-agentic-labs.git
git branch -M main
git push -u origin main
```

If you have the GitHub CLI (`gh`) set up, step 4 collapses to:

```bash
gh repo create gjoby/minio-agentic-labs --private --source=. --remote=origin --push
```

```bash
# 5. Verify
git log --oneline -1
git remote -v
# In the browser, open github.com/gjoby/minio-agentic-labs and confirm
# the lock icon / "Private" label and that no .env file is listed.
```

Later changes, same rhythm every time:

```bash
git status
git add <only the files you changed>
git commit -m "describe the change"
git push
```

Keep the repo **private** until you decide otherwise. Do not share a repo
link in applications until the push is done and you have verified the
repo opens the way you expect.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `scp`/`ssh` host key warning | `ssh-keygen -R YOUR-SERVER` on the Mac, retry |
| `unzip: command not found` | Use `python3 -m zipfile -e <zip> .` (step 4) |
| Labs: connection refused on 9000 | MinIO not up: `docker compose ps`, `docker compose logs minio` |
| Labs: `InvalidAccessKeyId` / signature error | `MINIO_SECRET_KEY` in your shell ≠ `MINIO_ROOT_PASSWORD` in `.env`; re-export (step 9). If you changed `.env` after first start, `docker compose down -v` once to reset, then `up -d` |
| Port 9000/9001 already in use | Another MinIO/stack is running: `docker ps`, stop it or change the host ports in `docker-compose.yml` (keep `127.0.0.1:` prefix) |
| `git push` permission denied | Mac key not loaded: `ssh -T git@github.com` should greet `gjoby`; if not, re-add `~/.ssh/id_ed25519.pub` in GitHub Settings → SSH keys |
| Push rejected, repo not empty | You created the GitHub repo with a README; either delete/recreate it empty+private, or `git pull --rebase origin main` then push |
