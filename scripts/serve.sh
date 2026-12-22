#!/bin/bash
# serve.sh <name> <base|patch> <database> <port> [schema] [any]: the renderer against one database.
# One worker, no tile cache. Shading and contours need elevation data, so they're off.
# With a schema from share.sh, it reads the route tables there. PostgreSQL then returns rows
# in the same order every time, without parallel workers, hash aggregation and synchronized
# scans. With `any`, it may use those, as it does for the map.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd); url="postgres://postgres@freemap-db/$3"
[ -z "${5:-}" ] || url="$url?options=-c%20search_path%3D$5,public"
[ -z "${5:-}" ] || [ -n "${6:-}" ] || url="$url%20-c%20max_parallel_workers_per_gather%3D0%20-c%20synchronize_seqscans%3Doff%20-c%20enable_hashagg%3Doff"
docker rm -f "render-$1" >/dev/null 2>&1 || true
docker run -d --name "render-$1" --network freemap -p "127.0.0.1:$4:4000" -v "$here/work/$2:/repo:ro" -w /repo freemap-renderer \
  freemap-outdoor-map --database-url "$url" --host 0.0.0.0 --port 4000 \
  --svg-base-path images --fonts-path fonts --mapping-path mapping.yaml --worker-count 1 --pool-max-size 8 \
  --allowed-scales 1,2 --serve-cached false \
  --tile-variants "/ png +routes-hiking,routes-horse,routes-bicycle,routes-ski; /routes png overlay +routes-hiking,routes-horse,routes-bicycle,routes-ski" >/dev/null
for _ in $(seq 60); do curl -sf "http://127.0.0.1:$4/routes/9/280/170@1x" -o /dev/null && exit 0; sleep 1; done
docker logs "render-$1" 2>&1 | tail -30; exit 1
