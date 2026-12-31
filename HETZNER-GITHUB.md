# Running the labs on a server (Hetzner or any Linux host)

Two machines:

- **Your laptop:** where you edit, commit and push to GitHub. No Docker needed.
- **A Linux server** (Ubuntu with Docker Engine and the compose plugin), called
  `YOUR-SERVER` below: where MinIO and the labs run. You log in as an ordinary
  user, called `YOUR-USER` below, not as root.

One image (`pgsty/minio`, pinned in `docker-compose.yml`; the official
community images were deleted, see LESSONS.md). MinIO listens on
**127.0.0.1 only** (`9000` API, `9001` console); nothing is opened to the
internet, and you reach the console through an SSH tunnel.

## 1. One-time setup on the server

Log in as your own user. These steps need `sudo` once:

```bash
ssh YOUR-USER@YOUR-SERVER

# Let your user run Docker without sudo, then log out and back in
sudo usermod -aG docker "$USER"
exit
ssh YOUR-USER@YOUR-SERVER
docker ps                     # should work without sudo now

# Python venv support, if it isn't installed yet
python3 -c 'import venv, ensurepip' 2>/dev/null || sudo apt-get install -y python3-venv
```

## 2. Get the labs and run them

```bash
cd ~
git clone https://github.com/gjoby/minio-agentic-labs.git
cd minio-agentic-labs
bash scripts/setup-hetzner.sh --test
```

The script writes `.env` with a random password if there isn't one (kept
on the server only, mode 600), starts MinIO, waits for its health check,
builds `.venv`, runs every lab, rebuilds `index.html` and, with `--test`,
runs pytest against MinIO.

Expect **257 checks passed across 24 labs** and **54 passed** from pytest.
Where DuckDB can't download its httpfs extension, Lab 20 reports that one
check as skipped and the total is 256.

If you already have a `.env` from an earlier copy, copy it in before running
the script so MinIO keeps the same password:
`cp ~/OLD-COPY/.env . && chmod 600 .env`.

## 3. Update later

```bash
cd ~/minio-agentic-labs
git pull
docker compose up -d          # picks up a changed image or healthcheck
bash scripts/setup-hetzner.sh
```

## 4. Clean up old runs

Each run makes a fresh `agent-labs-<timestamp>` bucket and a locked
`-audit` bucket for Lab 17, about 38 MB per run:

```bash
set -a; . ./.env; set +a
export MINIO_ACCESS_KEY=$MINIO_ROOT_USER MINIO_SECRET_KEY=$MINIO_ROOT_PASSWORD
.venv/bin/python tools/cleanup_buckets.py                                # dry run
.venv/bin/python tools/cleanup_buckets.py --yes --bypass-governance      # keep the newest 2 runs
```

A COMPLIANCE-locked record can't be deleted by anyone until its date passes
(two minutes in Lab 17); run the tool again later for those buckets.

## 5. See the MinIO console (optional)

On your **laptop**, open a tunnel and leave that terminal open:

```bash
ssh -L 9001:127.0.0.1:9001 YOUR-USER@YOUR-SERVER
```

Browse to `http://127.0.0.1:9001` and log in with the user and password from
`.env` on the server. Close the tunnel with Ctrl-C when done. Don't open
9000 or 9001 in any firewall.

## 6. Stop MinIO

```bash
cd ~/minio-agentic-labs
docker compose down           # stops MinIO, keeps the data volume
# docker compose down -v      # also deletes all lab data
```

## 7. Changing the repo

Work on your laptop, then the same rhythm every time:

```bash
git status                    # read it: no .env, no .venv, no results.json
git add <only the files you changed>
git commit -m "describe the change"
git push
```

`.env`, `.venv/`, caches and `results.json` are in `.gitignore`. The only
password-looking strings in the code are the community MinIO local-dev
defaults (`minioadmin`) used as fallbacks; your real password lives only in
`.env` on the server. GitHub Actions runs every lab on a MinIO container on
each push.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `permission denied ... docker.sock` | Your user isn't in the `docker` group yet: step 1, then log out and back in |
| `ssh` host key warning | `ssh-keygen -R YOUR-SERVER` on the laptop, then retry |
| Labs: connection refused on 9000 | MinIO isn't up: `docker compose ps`, `docker compose logs minio` |
| Labs: `InvalidAccessKeyId` or a signature error | Your shell's `MINIO_SECRET_KEY` isn't `.env`'s `MINIO_ROOT_PASSWORD`. If you changed `.env` after the first start, `docker compose down -v` once, then `up -d` |
| Port 9000 or 9001 already in use | Another MinIO is running: `docker ps`, stop it or change the host ports in `docker-compose.yml` (keep the `127.0.0.1:` prefix) |
| The script stops at `python3-venv` | Install it once with `sudo` (step 1), then re-run |
