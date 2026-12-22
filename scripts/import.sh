#!/bin/bash
# import.sh <database> <base|patch> <extract> [imposm options]
# "Importing OSM data" in the README, step by step. Runs in the freemap-db container.
set -euo pipefail
db=$1 repo=/evidence/work/$2 extract=$3; shift 3
dropdb --if-exists --force "$db" 2>/dev/null; createdb "$db"
export PGDATABASE=$db PGPASSWORD=x
psql -qX < "$repo/sql/initial.sql" >/dev/null 2>&1
rm -rf "/work/$db"; mkdir -p "/work/$db"
conn="postgis://postgres@localhost/$db" log=/work/$db/import.log
/usr/bin/time -o "/work/$db/time" -f '%e %U %M' \
  imposm import -connection "$conn" -mapping "$repo/mapping.yaml" -read "$extract" -diff -write \
  -cachedir "/work/$db/cache" -diffdir "/work/$db/diff" -overwritecache -optimize "$@" >"$log" 2>&1 || { tail -20 "$log"; exit 1; }
imposm import -connection "$conn" -mapping "$repo/mapping.yaml" -deployproduction >>"$log" 2>&1
psql -qX -v ON_ERROR_STOP=1 < "$repo/sql/additional.sql"
psql -qX -v ON_ERROR_STOP=1 < /evidence/scripts/stubs.sql
psql -qX -c 'VACUUM ANALYZE'
read -r wall cpu mem < "/work/$db/time"
echo "$db import: $wall s wall, $cpu s user, $((mem / 1024)) MiB peak"
