#!/bin/bash
# fixture.sh: the rules, diff updates and existing databases, on made-up relations.
set -uo pipefail
cd "$(dirname "$0")/.."; failed=0
db() { docker exec freemap-db "$@"; }
import() { db /evidence/scripts/import.sh "$1" "$2" "/work/$3.osm.pbf" >/dev/null || exit 1; }
update() { db imposm diff -connection "postgis://postgres@localhost/$1" -mapping "$2" -cachedir "/work/$1/cache" -diffdir "/work/$1/diff" "/work/$3.osc.gz" >/tmp/diff.log 2>&1 || { tail /tmp/diff.log; exit 1; }; }
check() { "$@" || failed=1; }
patch=/evidence/work/patch/mapping.yaml

python3 scripts/fixture.py work; python3 scripts/edit_fixture.py work/lists.osm work/edited.osm
sed 's/\(<relation id="[0-9]*"\) version="[0-9]*"/\1 version="9"/' work/edited.osm > work/touched.osm
for f in lists separate edited touched; do db osmium cat "/evidence/work/$f.osm" -O -o "/work/$f.osm.pbf"; done
db osmium derive-changes /work/lists.osm.pbf /work/edited.osm.pbf -O -o /work/edits.osc.gz
db osmium derive-changes /work/edited.osm.pbf /work/touched.osm.pbf -O -o /work/touches.osc.gz

echo "## Each relation with lists against the equivalent separate relations"
import separate base separate; import lists_base base lists; import lists_patch patch lists
echo "### patch"; check python3 scripts/check_fixture.py lists_patch separate
echo "### upstream, which has to fail"; python3 scripts/check_fixture.py lists_base separate && failed=1

echo; echo "## Tiles: relations with lists (patch) against separate relations (upstream)"
python3 -c 'import json; from sys import path; path.insert(0, "scripts"); from lib import OFFSET, query
json.dump([i for i, in query("lists_patch", "SELECT DISTINCT osm_id FROM osm_routes")], open("work/lists.json", "w"))'
check scripts/serve.sh base base separate 4001; check scripts/serve.sh patch patch lists_patch 4002
# At z12 a way in several relations is drawn once for each on the base map, a way in one relation once.
check python3 scripts/render.py tiles 4001 4002 lists_patch with 400 12
db psql -qd lists_patch -c "CREATE TABLE repeated AS SELECT osm_id, type FROM osm_routes GROUP BY 1, 2 HAVING count(*) > 1"
echo "routes with a repeated row in lists_patch: $(db psql -d lists_patch -Atc 'SELECT count(*) FROM repeated')"

echo; echo "## Diff updates against a fresh import of the same data (patch)"
import diffed patch lists; import fresh patch edited
update diffed $patch edits; echo "after the edits:"; check python3 scripts/compare.py --round fresh diffed
update diffed $patch touches; echo "after touching every relation:"; check python3 scripts/compare.py --round fresh diffed
db psql -qd diffed -c "UPDATE osm_route_members SET geometry = ST_Translate(geometry, 1, 0) WHERE id = (SELECT min(id) FROM osm_route_members)"
echo "with one member moved by 1 m, which has to fail:"; python3 scripts/compare.py --round fresh diffed && failed=1

echo; echo "## A database imported with the upstream mapping, updated with the new one"
import existing base lists; update existing $patch edits
echo "after the edits:"; python3 scripts/compare.py --round fresh existing
update existing $patch touches; echo "after touching every relation:"; check python3 scripts/compare.py --round fresh existing

echo; echo "## Why route_members isn't simply given multi_values: [route]"
python3 - <<'P'
s = open("work/patch/mapping.yaml").read()
i = s.index("    # Matched by `type`"); j = s.index("    columns:", i)
values = [l for l in s[i:j].splitlines() if l.startswith("          - ")]
open("work/simple.yaml", "w").write(s[:i] + "    multi_values: [route]\n    mapping:\n      route:\n" + "\n".join(l[2:] for l in values) + "\n" + s[j:])
P
mkdir -p work/simple; cp -r work/patch/sql work/simple/; cp work/simple.yaml work/simple/mapping.yaml
import simple simple lists; update simple /evidence/work/simple/mapping.yaml edits
for d in fresh diffed simple; do rows=$(db psql -d $d -AtF ' ' -c "SELECT (SELECT max(n) FROM (SELECT count(*) n FROM osm_route_members GROUP BY osm_id, member) a), (SELECT max(n) FROM (SELECT count(*) n FROM osm_route_members_gen1 GROUP BY osm_id, member) a), (SELECT max(n) FROM (SELECT count(*) n FROM osm_route_members_gen0 GROUP BY osm_id, member) a)")
  echo "$d: most rows for one member way in route_members, gen1, gen0: $rows"; [ $d = simple ] || check [ "$rows" = "1 1 1" ]; done
exit $failed
