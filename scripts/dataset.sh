#!/bin/bash
# dataset.sh <name> <import pairs> <base|patch first> <tiles per zoom> <timing repeats> [split] [old]
# Imports an extract with both mappings, alternating, keeps both databases, and compares
# the tables, the tiles and the time of everything that reads them.
#   split: also compare with separate relations in place of each relation with lists
#   old:   also update an upstream database with one change file of those relations
set -euo pipefail
cd "$(dirname "$0")/.."; name=$1 pairs=$2 first=$3 tiles=$4 repeats=$5; shift 5; extras=" $* "
db() { docker exec freemap-db "$@"; }
pbf=/evidence/data/$name.osm.pbf; limit="-limitto /evidence/work/patch/limit-europe.geojson -limittocachebuffer 10000"
import() { sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null; db /evidence/scripts/import.sh "${name}_$1" "$2" "$3" $limit; df -h --output=used,avail / | tail -1 | sed 's/^/  disk used, free: /'; }
failed=0; check() { "$@" || failed=1; }
section() { echo; echo "## $*"; }

section "Extract"
db osmium fileinfo -g header.option.osmosis_replication_timestamp "$pbf"
db osmium tags-filter -R "$pbf" r/type=route -O -o /work/routes.osm.pbf 2>/dev/null; db osmium cat -f opl /work/routes.osm.pbf > work/routes.opl
db osmium check-refs -r -i "$pbf" 2>/dev/null > work/missing.txt || true
python3 - <<'P'
import collections, json, sys
sys.path.insert(0, "scripts")
from lib import OFFSET, is_list, relations
lists = [(i, t) for i, t, _, _ in relations("work/routes.opl") if is_list(t)]
json.dump([OFFSET - i for i, _ in lists], open("work/lists.json", "w"))
print(len(lists), "relations with lists:", collections.Counter((t["route"], t.get("network")) for _, t in lists).most_common(12))
P

section "Imports, alternating"
other=patch; [ "$first" = patch ] && other=base
for n in $(seq "$pairs"); do
  order="$first $other"; [ $((n % 2)) = 0 ] && order="$other $first"
  for side in $order; do import $side $side "$pbf"; db rm -rf "/work/${name}_$side/cache" "/work/${name}_$side/diff"; done
done | tee "out/$name-imports.txt"
python3 - "out/$name-imports.txt" <<'P'
import re, statistics as st, sys
runs = {}
for side, *v in re.findall(r"_(base|patch) import: ([\d.]+) s wall, ([\d.]+) s user, (\d+) MiB", open(sys.argv[1]).read()):
    runs.setdefault(side, []).append([float(x) for x in v])
for side, v in runs.items():
    print(side, " ".join(f"{what} median {st.median(c):.1f} [{min(c):.1f}-{max(c):.1f}] {unit};" for what, unit, c in zip(("wall", "user", "peak memory"), ("s", "s", "MiB"), zip(*v))), f"{len(v)} runs")
P

section "Size"
for side in base patch; do db psql -d "${name}_$side" -AtF ', ' -c "SELECT '$side: database ' || pg_database_size(current_database()) || ' B', 'route tables ' || sum(pg_total_relation_size(oid)) || ' B', (SELECT count(*) FROM osm_routes) || ' routes', (SELECT count(*) FROM osm_route_members) || ' members' FROM pg_class WHERE relkind = 'r' AND relname ~ '^osm_route'"; done

section "Tables"
check python3 scripts/compare.py "${name}_base" "${name}_patch" work/routes.opl

section "Tiles, upstream against patch"
scripts/serve.sh base base "${name}_base" 4001; scripts/serve.sh patch patch "${name}_patch" 4002
python3 scripts/render.py tiles "${name}_base" 4001 "${name}_patch" 4002 without "$tiles" || failed=1
python3 scripts/render.py tiles "${name}_base" 4001 "${name}_patch" 4002 with "$tiles" any | tail -1

section "Queries on the route tables, alternating"
python3 scripts/render.py sql "${name}_base" 4001 "${name}_patch" 4002 "$repeats" "out/$name"
section "Whole tiles over HTTP, alternating"
python3 scripts/render.py bench "${name}_base" 4001 "${name}_patch" 4002 "$repeats" "out/$name"

section "Pictures"
while read -r place dataset target zoom cols rows; do
  if [ "$dataset" = "$name" ]; then python3 scripts/render.py picture 4001 4002 "${name}_patch" "$place" "$target" "$zoom" "$cols" "$rows"; fi
done < places.txt

if [[ $extras == *" split "* ]]; then
  section "Tiles, separate relations (upstream mapping) against lists (patch)"
  db bash -c "osmium cat -t node -t way $pbf -O -o /work/nw.osm.pbf 2>/dev/null; osmium cat -t relation -f opl $pbf" 2>/dev/null | python3 scripts/split.py > work/split.opl
  db osmium cat /work/nw.osm.pbf /evidence/work/split.opl -O -o /work/split.osm.pbf 2>/dev/null
  import split base /work/split.osm.pbf; db rm -rf "/work/${name}_split" /work/nw.osm.pbf /work/split.osm.pbf
  scripts/serve.sh base base "${name}_split" 4001
  # At z12 a way in several relations is drawn once for each on the base map, a way in one relation once.
  check python3 scripts/render.py tiles "${name}_split" 4001 "${name}_patch" 4002 with "$tiles" 12

  section "Tiles and an export with a legend, every osm_routes row twice against once"
  docker rm -f render-base render-patch >/dev/null
  db createdb -T "${name}_patch" "${name}_twice"
  db psql -d "${name}_twice" -qc "INSERT INTO osm_routes SELECT nextval(pg_get_serial_sequence('osm_routes', 'id')), $(db psql -d "${name}_twice" -Atc "SELECT string_agg(quote_ident(attname), ', ' ORDER BY attnum) FROM pg_attribute WHERE attrelid = 'osm_routes'::regclass AND attnum > 0 AND attname <> 'id'") FROM osm_routes" -c "SELECT count(*) AS rows, count(DISTINCT (osm_id, type)) AS distinct_routes FROM osm_routes"
  scripts/serve.sh base patch "${name}_twice" 4001; scripts/serve.sh patch patch "${name}_patch" 4002
  check python3 scripts/render.py tiles "${name}_twice" 4001 "${name}_patch" 4002 with "$tiles"
  python3 scripts/render.py tiles "${name}_twice" 4001 "${name}_patch" 4002 without "$tiles" | tail -1 || failed=1
  while read -r target; do
    for z in 14 15; do check python3 scripts/render.py export 4001 4002 "${name}_patch" "$target" $z; done
  done < <(awk -v n="$name" '$2 == n && !seen[$3]++ {print $3}' places.txt)
fi

if [[ $extras == *" old "* ]]; then
  section "An upstream database, updated with one change file of the relations with lists"
  import old base "$pbf"
  echo "two imports with the upstream mapping, for comparison:"; python3 scripts/compare.py "${name}_base" "${name}_old" || true
  db osmium tags-filter -R "$pbf" 'r/route=*;*' 'r/network=*;*' -O -o /work/lists.osc.gz 2>/dev/null
  db bash -c "/usr/bin/time -f '%e s' imposm diff -connection postgis://postgres@localhost/${name}_old -mapping /evidence/work/patch/mapping.yaml -cachedir /work/${name}_old/cache -diffdir /work/${name}_old/diff $limit /work/lists.osc.gz 2>&1 | tail -3"
  check python3 scripts/compare.py --round "${name}_patch" "${name}_old"
fi
exit $failed
