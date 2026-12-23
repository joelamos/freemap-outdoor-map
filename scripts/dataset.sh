#!/bin/bash
# dataset.sh <name> <import pairs> <base|patch first> <tiles per zoom> <timing repeats> [split] [old] [imports] [members]
# Imports an extract with both mappings, alternating, keeps both databases, and compares
# the tables, what the renderer reads for every member, tiles, and times.
#   split: also compare with separate relations in place of each relation with lists
#   imports: stop after comparing the tables
#   members: only import the route relations with their members, and leave out tiles and times
#   old:   also update an upstream database with one change file of those relations
set -euo pipefail
cd "$(dirname "$0")/.."; name=$1 pairs=$2 first=$3 tiles=$4 repeats=$5; shift 5; extras=" $* "; base=${name}_base patch=${name}_patch
db() { docker exec freemap-db "$@"; }
pbf=/evidence/data/$name.osm.pbf; limit="-limitto /evidence/work/patch/limit-europe.geojson -limittocachebuffer 10000"
import() { sync; echo 3 | sudo tee /proc/sys/vm/drop_caches >/dev/null; db /evidence/scripts/import.sh "${name}_$1" "$2" "$3" $limit; df -h --output=used,avail / | tail -1 | sed 's/^/  disk used, free: /'; swapped; }
failed=0; check() { "$@" || failed=1; }
only_members=; [[ $extras != *" members "* ]] || only_members=1
full() { [ -n "$only_members" ] || check "$@"; }
section() { echo; echo "## $*"; }
swapped() { echo "  pages swapped in, out since boot: $(awk '/^pswp/ {printf "%s ", $2}' /proc/vmstat)"; }

section "Extract"
db osmium fileinfo -g header.option.osmosis_replication_timestamp "$pbf"
db osmium tags-filter -R "$pbf" r/type=route -O -o /work/routes.osm.pbf 2>/dev/null; db osmium cat -f opl /work/routes.osm.pbf > work/routes.opl
db osmium tags-filter "$pbf" r/type=route -O -o /work/whole.osm.pbf 2>/dev/null; db osmium cat -t way -f opl /work/whole.osm.pbf 2>/dev/null | cut -d' ' -f1 > work/ways.txt
python3 - <<'P'
import collections, json, sys
sys.path.insert(0, "scripts")
from lib import OFFSET, is_list, relations
lists = [(i, t) for i, t, _, _ in relations("work/routes.opl") if is_list(t)]
json.dump([OFFSET - i for i, _ in lists], open("work/lists.json", "w"))
first = (next((m.split("@")[0] for m in ms if m[0] in "nw"), "") for _, _, ms, _ in relations("work/routes.opl"))
print(*sorted({m for m in first if m.startswith("n")}), sep="\n", file=open("work/first.txt", "w"))
print(len(lists), "relations with lists:", collections.Counter((t["route"], t.get("network")) for _, t in lists).most_common(12))
P
db osmium getid -i /evidence/work/first.txt -f opl /work/whole.osm.pbf 2>/dev/null | cut -d' ' -f1 > work/nodes.txt || true
echo "relations that start with a node: $(grep -c n work/first.txt || true) such nodes, $(grep -c n work/nodes.txt || true) of them in the extract"
[ -z "$only_members" ] || pbf=/work/whole.osm.pbf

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
check python3 scripts/compare.py "$base" "$patch" work/routes.opl
[[ $extras != *" imports "* ]] || exit $failed

if [ -z "$only_members" ]; then
section "Queries on the route tables, alternating (two databases, the planner's own choices)"
check scripts/serve.sh base base "$base" 4001; check scripts/serve.sh patch patch "$patch" 4002
check python3 scripts/render.py sql "$base" 4001 "$patch" 4002 "$repeats" "out/$name"
section "Whole tiles over HTTP, alternating (two databases, the planner's own choices)"
check python3 scripts/render.py bench "$base" 4001 "$patch" 4002 "$repeats" "out/$name"; swapped

section "Plans of the queries on the route tables, after ANALYZE 20 times on each side"
check python3 scripts/render.py plans "$base" "$patch" "out/$name"

section "Pictures"
while read -r place dataset target zoom cols rows; do
  if [ "$dataset" = "$name" ]; then check python3 scripts/render.py picture 4001 4002 "$patch" "$place" "$target" "$zoom" "$cols" "$rows" </dev/null; fi
done < places.txt

fi

# From here on everything is read from one database, except the route tables. For comparing
# results, rows come in a fixed order: see serve.sh.
check scripts/share.sh "$base" "$base" r_base; check scripts/share.sh "$patch" "$base" r_patch
if [ -z "$only_members" ]; then
section "Whole tiles over HTTP, alternating (one database with both sets of route tables, the planner's own choices)"
check scripts/serve.sh base base "$base" 4001 r_base any; check scripts/serve.sh patch patch "$base" 4002 r_patch any
check python3 scripts/render.py bench "$base" 4001 "$patch" 4002 "$repeats" "out/$name-swapped"; swapped
fi

section "Upstream against patch: every member outside relations with lists, and tiles away from them"
check scripts/serve.sh base base "$base" 4001 r_base; check scripts/serve.sh patch patch "$base" 4002 r_patch
check python3 scripts/render.py members "$base" 4002 r_base r_patch ordinary
full python3 scripts/render.py tiles 4001 4002 "$patch" without "$tiles"
[ -n "$only_members" ] || python3 scripts/render.py tiles 4001 4002 "$patch" with "$tiles" any | tail -1 || failed=1

if [[ $extras == *" split "* ]]; then
  section "Separate relations (upstream mapping) against lists (patch): every member, tiles and time"
  db osmium cat -t node -t way /work/whole.osm.pbf -O -o /work/nw.osm.pbf 2>/dev/null
  db osmium cat -t relation -f opl /work/whole.osm.pbf 2>/dev/null | python3 scripts/split.py > work/split.opl
  db osmium cat /work/nw.osm.pbf /evidence/work/split.opl -O -o /work/split.osm.pbf 2>/dev/null
  import split base /work/split.osm.pbf
  check scripts/share.sh "${name}_split" "$base" r_split; check scripts/serve.sh base base "$base" 4001 r_split
  check python3 scripts/render.py members "$base" 4002 r_split r_patch all
  # At z12 a way in several relations is drawn once for each on the base map, a way in one relation once.
  full python3 scripts/render.py tiles 4001 4002 "$patch" with "$tiles" 12
  full python3 scripts/render.py bench "$base" 4001 "$patch" 4002 "$repeats" "out/$name-separate" separate; swapped

  section "Every osm_routes row twice against once: every member, tiles and exports with a legend"
  db psql -qd "$base" -c "SET client_min_messages = warning" -c "DROP SCHEMA r_split CASCADE"
  check scripts/share.sh "$patch" "$base" r_twice
  db psql -qd "$base" -c "ALTER TABLE r_twice.osm_routes DROP CONSTRAINT osm_routes_pkey" -c "INSERT INTO r_twice.osm_routes SELECT * FROM r_twice.osm_routes" -c "ANALYZE r_twice.osm_routes" -c "SELECT count(*) AS rows, count(DISTINCT (osm_id, type)) AS distinct_routes FROM r_twice.osm_routes"
  check scripts/serve.sh base patch "$base" 4001 r_twice
  check python3 scripts/render.py members "$base" 4002 r_twice r_patch all
  full python3 scripts/render.py tiles 4001 4002 "$patch" with "$tiles"
  for target in $(awk -v n="$name" '$2 == n && !seen[$3]++ {print $3}' places.txt); do
    for z in 14 15; do full python3 scripts/render.py export 4001 4002 "$patch" "$target" $z; done
  done

  section "Control: the same rows once, stored in reverse order"
  echo "ids that are both a node and a way in a route: $(db psql -d "$base" -Atc "SELECT count(*) FROM (SELECT member FROM r_patch.osm_route_members WHERE type < 2 GROUP BY member HAVING count(DISTINCT type) > 1) AS m")"
  db psql -qd "$base" -c "SET client_min_messages = warning" -c "DROP SCHEMA r_twice CASCADE" -c "CREATE SCHEMA r_reversed"
  for t in osm_routes osm_route_members osm_route_members_gen1 osm_route_members_gen0; do
    db psql -qd "$base" -c "CREATE TABLE r_reversed.$t (LIKE r_patch.$t INCLUDING ALL)" -c "INSERT INTO r_reversed.$t SELECT * FROM r_patch.$t ORDER BY ctid DESC" -c "ANALYZE r_reversed.$t"
  done
  check python3 scripts/render.py members "$base" 4002 r_reversed r_patch all
fi

if [[ $extras == *" old "* ]]; then
  section "An upstream database, updated with one change file of the relations with lists"
  import old base "$pbf"
  echo "two imports with the upstream mapping, for comparison:"; python3 scripts/compare.py "$base" "${name}_old" || true
  # /work/routes.osm.pbf has the relations with type=route and nothing else.
  db osmium tags-filter -R /work/routes.osm.pbf 'r/route=*;*' 'r/network=*;*' -O -o /work/lists.osc.gz 2>/dev/null
  state="/work/${name}_old/diff/last.state.txt"; echo "last.state.txt before: $(db grep -i sequence $state)"; db cp -p $state $state.saved
  db bash -c "/usr/bin/time -f '%e s' imposm diff -connection postgis://postgres@localhost/${name}_old -mapping /evidence/work/patch/mapping.yaml -cachedir /work/${name}_old/cache -diffdir /work/${name}_old/diff $limit /work/lists.osc.gz 2>&1 | tail -3"
  echo "last.state.txt after: $(db grep -i sequence $state) (a change file without a state resets it)"
  db mv $state.saved $state; echo "last.state.txt restored: $(db grep -i sequence $state)"
  check python3 scripts/compare.py --round "$patch" "${name}_old"
fi
exit $failed
