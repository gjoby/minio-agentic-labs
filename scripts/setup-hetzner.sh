#!/usr/bin/env bash
# One-command setup and run on the Hetzner server (or any Linux host with Docker).
#   bash scripts/setup-hetzner.sh          # start MinIO, build the venv, run every lab
#   bash scripts/setup-hetzner.sh --test   # also run the pytest suite against MinIO
# Safe to re-run. MinIO stays on 127.0.0.1 only. Run it as your own user (in the
# docker group), not as root. Nothing is installed system-wide; if python3-venv is
# missing it stops and tells you the one sudo command to run.
set -euo pipefail
cd "$(dirname "$0")/.."

command -v docker >/dev/null || { echo "Docker is not installed. Install Docker Engine and the compose plugin first."; exit 1; }
docker info >/dev/null 2>&1 || { echo "Can't reach Docker. Add your user to the docker group: sudo usermod -aG docker \"\$USER\", then log out and back in."; exit 1; }
docker compose version >/dev/null || { echo "The docker compose plugin is missing."; exit 1; }

if [ ! -f .env ]; then
  pw=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
  sed "s|^MINIO_ROOT_PASSWORD=.*|MINIO_ROOT_PASSWORD=${pw}|" .env.example > .env
  chmod 600 .env
  echo "Wrote .env with a random password (kept on this server only)."
fi
set -a; . ./.env; set +a

docker compose up -d
echo -n "Waiting for MinIO"
for _ in $(seq 1 60); do
  curl -sf http://127.0.0.1:9000/minio/health/live >/dev/null && { echo " ok"; break; }
  echo -n "."; sleep 1
done
curl -sf http://127.0.0.1:9000/minio/health/live >/dev/null || { echo; echo "MinIO did not come up: docker compose logs minio"; exit 1; }

if ! python3 -c 'import venv, ensurepip' 2>/dev/null; then
  echo "python3-venv is missing. Install it once with: sudo apt-get install -y python3-venv"
  exit 1
fi
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements-extras.txt

export MINIO_ENDPOINT=http://127.0.0.1:9000
export MINIO_ACCESS_KEY="$MINIO_ROOT_USER" MINIO_SECRET_KEY="$MINIO_ROOT_PASSWORD"
.venv/bin/python run_all.py --json results.json
.venv/bin/python tools/build_guide.py results.json
if [ "${1:-}" = "--test" ]; then
  LABS_LIVE=1 .venv/bin/python -m pytest tests -q
fi
echo "Done. results.json and index.html are in $(pwd)."
