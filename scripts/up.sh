#!/bin/bash
# up.sh: check out both commits next to the evidence and start the database.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd); source "$here/versions.sh"; cd "$here"
mkdir -p work data out
[ -d work/patch ] || { git clone -q "$FORK" work/patch; git -C work/patch checkout -q "$PATCH"; }
[ -d work/base ] || git -C work/patch worktree add -q ../base "$BASE"
echo "difference between the two checkouts: $(git -C work/patch diff --stat "$BASE" "$PATCH" | tail -1)"
docker network create freemap >/dev/null 2>&1 || true
docker rm -f freemap-db >/dev/null 2>&1 || true
mem=$(awk '/MemTotal/ {print int($2 / 1048576)}' /proc/meminfo)
docker run -d --name freemap-db --network freemap -p 127.0.0.1:5432:5432 --shm-size=2g \
  -v freemap-pg:/var/lib/postgresql/data -v freemap-work:/work -v "$here:/evidence" freemap-db \
  postgres -c listen_addresses='*' -c shared_buffers=$((mem / 4))GB -c effective_cache_size=$((mem / 2))GB \
  -c work_mem=64MB -c maintenance_work_mem="${MAINTENANCE_MEM:-1GB}" -c max_wal_size=8GB -c wal_level=minimal -c max_wal_senders=0 -c random_page_cost=1.1 >/dev/null
until docker exec freemap-db pg_isready -q -h 127.0.0.1; do sleep 1; done
