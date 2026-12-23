#!/bin/bash
# pois.sh <name> <times>
# Reads the multipolygons of an extract once, writes their points of interest several times
# with the upstream mapping, and shows the rows that differ from the first time. Stops
# once two of them did.
set -euo pipefail
cd "$(dirname "$0")/.."; name=$1 times=$2
db() { docker exec freemap-db "$@"; }
limit="-limitto /evidence/work/base/limit-europe.geojson -limittocachebuffer 10000"
awk '/^generalized_tables:/ {skip = 1} /^tables:/ {skip = 0; tables = 1; print; next}
     tables && /^  [a-z_]+:/ {skip = $1 != "pois:"} !skip' work/base/mapping.yaml > work/pois.yaml
date -u +%T; db osmium tags-filter "/evidence/data/$name.osm.pbf" r/type=multipolygon,boundary -O -o /work/areas.osm.pbf 2>/dev/null
db imposm import -mapping /evidence/work/pois.yaml -read /work/areas.osm.pbf -cachedir /work/pois -overwritecache $limit 2>&1 | tail -1
differed=0
for n in $(seq "$times"); do
  date -u +%T; d=${name}_pois$n; db createdb "$d"; docker exec -i freemap-db psql -qX "$d" < work/base/sql/initial.sql >/dev/null 2>&1
  for step in "-write $limit" -deployproduction; do
    db imposm import -connection "postgis://postgres@localhost/$d" -mapping /evidence/work/pois.yaml -cachedir /work/pois $step 2>&1 | tail -1
  done
  if [ "$n" -gt 1 ]; then
    python3 scripts/compare.py "${name}_pois1" "$d" || differed=$((differed + 1))
    db dropdb "$d"; [ $differed -lt 2 ] || break
  fi
done
echo "$differed of $((n - 1)) differed from the first"
