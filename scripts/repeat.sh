#!/bin/bash
# repeat.sh <name> <times>
# What varies between two imports with the same mapping: reads the multipolygons of an
# extract once, writes the tables that hold them several times with the upstream mapping,
# and compares each time with the first.
set -euo pipefail
cd "$(dirname "$0")/.."; name=$1 times=$2
db() { docker exec freemap-db "$@"; }
limit="-limitto /evidence/work/base/limit-europe.geojson -limittocachebuffer 10000"
awk '/^[a-z_]+:/ {tables = /tables:/; skip = 0}
     tables && /^  [a-z_0-9]+:/ {skip = $1 !~ /^(pois|(landcovers|waterareas)(_gen[01])?):$/} !skip' work/base/mapping.yaml > work/areas.yaml
db osmium tags-filter "/evidence/data/$name.osm.pbf" r/type=multipolygon,boundary -O -o /work/areas.osm.pbf 2>/dev/null
db imposm import -mapping /evidence/work/areas.yaml -read /work/areas.osm.pbf -cachedir /work/areas -overwritecache $limit 2>&1 | tail -1
failed=0
for n in $(seq "$times"); do
  d=${name}_areas$n; db createdb "$d"; docker exec -i freemap-db psql -qX "$d" < work/base/sql/initial.sql >/dev/null 2>&1
  for step in "-write $limit" -deployproduction; do
    db imposm import -connection "postgis://postgres@localhost/$d" -mapping /evidence/work/areas.yaml -cachedir /work/areas $step > work/areas.log 2>&1 || { tail work/areas.log; exit 1; }
  done
  if [ "$n" -gt 1 ]; then
    echo; echo "## Import $n against import 1"
    python3 scripts/compare.py "${name}_areas1" "$d" || failed=$((failed + 1))
    db dropdb "$d"
  fi
done
echo; echo "$failed of $((times - 1)) differ in another way than compare.py expects"
[ $failed = 0 ]
