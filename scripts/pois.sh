#!/bin/bash
# pois.sh <name> <times>
# Reads an extract once, writes its points of interest several times with the upstream
# mapping, and shows the rows that differ from the first time.
set -euo pipefail
cd "$(dirname "$0")/.."; name=$1 times=$2
db() { docker exec freemap-db "$@"; }
limit="-limitto /evidence/work/base/limit-europe.geojson -limittocachebuffer 10000"
awk '/^generalized_tables:/ {skip = 1} /^tables:/ {skip = 0; tables = 1; print; next}
     tables && /^  [a-z_]+:/ {skip = $1 != "pois:"} !skip' work/base/mapping.yaml > work/pois.yaml
grep -c . work/pois.yaml; date -u +%T
db imposm import -mapping /evidence/work/pois.yaml -read "/evidence/data/$name.osm.pbf" -cachedir /work/pois -overwritecache $limit 2>&1 | tail -1
for n in $(seq "$times"); do
  date -u +%T; d=${name}_pois$n; db createdb "$d"; docker exec -i freemap-db psql -qX "$d" < work/base/sql/initial.sql >/dev/null 2>&1
  for step in "-write $limit" -deployproduction; do
    db imposm import -connection "postgis://postgres@localhost/$d" -mapping /evidence/work/pois.yaml -cachedir /work/pois $step 2>&1 | tail -1
  done
  [ "$n" = 1 ] || python3 scripts/compare.py "${name}_pois1" "$d" || true
done
