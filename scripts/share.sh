#!/bin/bash
# share.sh <from database> <to database> <schema>
# Copies the four route tables of one database into a schema of another, in a fixed row
# order. Two renderers that find them through different search paths then read the same
# rows of everything else, in the same order, and can only differ because of the routes.
set -euo pipefail
sql() { docker exec -i freemap-db psql -qX -v ON_ERROR_STOP=1 "$@"; }
# split.py's made-up ids sort where the relation they replace does.
rel="CASE WHEN osm_id <= -100001000000000000 THEN div(-osm_id - 100001000000000000, 100) ELSE -osm_id - 100000000000000000 END"
sql -d "$2" -c "SET client_min_messages = warning" -c "DROP SCHEMA IF EXISTS $3 CASCADE" -c "CREATE SCHEMA $3"
for t in osm_routes osm_route_members osm_route_members_gen1 osm_route_members_gen0; do
  order="$rel, type, id"; [ $t = osm_routes ] || order="$rel, member, type, role, geometry::text, osm_id"
  sql -d "$2" -c "CREATE TABLE $3.$t (LIKE public.$t INCLUDING ALL)"
  sql -d "$1" -c "COPY (SELECT * FROM public.$t ORDER BY $order) TO STDOUT" | sql -d "$2" -c "COPY $3.$t FROM STDIN"
  sql -d "$2" -c "ANALYZE $3.$t"
done
