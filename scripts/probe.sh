#!/bin/bash
# probe.sh germany: only the routes and their ways. Doubles osm_routes, and stores the same rows in reverse.
set -euo pipefail
cd "$(dirname "$0")/.."; name=$1
db() { docker exec freemap-db "$@"; }
db osmium tags-filter "/evidence/data/$name.osm.pbf" r/type=route -O -o /work/whole.osm.pbf 2>/dev/null
db /evidence/scripts/import.sh probe patch /work/whole.osm.pbf -limitto /evidence/work/patch/limit-europe.geojson -limittocachebuffer 10000
echo '[]' > work/lists.json
for s in r_patch r_twice; do scripts/share.sh probe probe $s; done
db psql -qd probe -c "ALTER TABLE r_twice.osm_routes DROP CONSTRAINT osm_routes_pkey" -c "INSERT INTO r_twice.osm_routes SELECT * FROM r_twice.osm_routes" -c "ANALYZE r_twice.osm_routes"
db psql -qd probe -c "CREATE SCHEMA r_reversed"
for t in osm_routes osm_route_members osm_route_members_gen1 osm_route_members_gen0; do
  db psql -qd probe -c "CREATE TABLE r_reversed.$t (LIKE r_patch.$t INCLUDING ALL)" -c "INSERT INTO r_reversed.$t SELECT * FROM r_patch.$t ORDER BY ctid DESC" -c "ANALYZE r_reversed.$t"
done
echo "ids that are both a node and a way member: $(db psql -d probe -Atc "SELECT count(*) FROM (SELECT member FROM osm_route_members GROUP BY member HAVING count(DISTINCT type) > 1) AS m")"
scripts/serve.sh patch patch probe 4002 r_patch
for other in r_twice r_reversed; do echo "## r_patch against $other"; python3 scripts/render.py members probe 4002 r_patch $other all || echo "unexplained differences"; done
