#!/usr/bin/env python3
"""compare.py [--round] <base db> <patch db> [relations.opl]

1. Compares every imported table of the two databases, row for row, without imposm's
   serial `id`: row count and an order-independent sum of 64-bit row hashes.
   --round compares coordinates to 10 cm: the importer's cache rounds them by about
   1 mm, which a diff update skips.
2. Checks every route relation of the extract against the rules, worked out here from
   its tags without imposm, and that only relations with lists differ.
"""
import sys
from collections import Counter

from lib import MODES, OFFSET, is_list, query, relations, separate

args = [a for a in sys.argv[1:] if a != "--round"]
base, patch, opl = (args + [None])[:3]


def columns(db, table):
    column = "CASE WHEN format_type(atttypid, NULL) LIKE '%geometry' THEN format('ST_SnapToGrid(%I, 0.1)', attname) ELSE quote_ident(attname) END"
    return ",".join(c for c, in query(db, f"""SELECT {column if '--round' in sys.argv else 'quote_ident(attname)'} FROM pg_attribute WHERE attrelid = 'public.{table}'::regclass
        AND attnum > 0 AND NOT attisdropped AND attname <> 'id' ORDER BY attnum"""))


tables = [t for t, in query(base, "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r' AND relname LIKE 'osm\\_%' ORDER BY 1")]
same, total, differ = 0, 0, []
for t in tables:
    cols = columns(base, t)
    assert cols == columns(patch, t), t
    sql = f"SELECT count(*), coalesce(sum(hashtextextended(ROW({cols})::text, 0)::numeric), 0) FROM {t}"
    a, b = query(base, sql)[0], query(patch, sql)[0]
    total += a[0]
    if a == b:
        same += 1
    else:
        differ.append((t, cols, a[0], b[0]))
print(f"{same} of {len(tables)} tables identical; {total} rows in all tables upstream")
if not opl:
    print(*(f"{t}: {na} -> {nb} rows" for t, _, na, nb in differ), sep="\n", end="\n" if differ else "")
    sys.exit(bool(differ))

tags = {i: t for i, t, _, _ in relations(opl)}
lists = {i for i, t in tags.items() if is_list(t)}
print(f"{sum(t.get('type') == 'route' and t.get('route') in MODES for t in tags.values())} relations with a single mapped route value, {len(lists)} with a list")
bad = 0
for t, cols, na, nb in differ:
    print(f"{t}: {na} -> {nb} rows")
    if not t.startswith("osm_route"):
        bad += 1
        continue
    each = f"SELECT osm_id, md5(ROW({cols})::text) FROM {t}"
    a, b = Counter(query(base, each)), Counter(query(patch, each))
    for label, d in (("gone", a - b), ("new", b - a)):
        ids = {OFFSET - i for i, _ in d}
        print(f"  {label}: {sum(d.values())} rows of {len(ids)} relations, {len(ids - lists)} of them without a list")
        bad += len(ids - lists)

RANK = "inrl"
got = {}
for i, mode, network in query(patch, "SELECT osm_id, type, network FROM osm_routes"):
    got.setdefault(OFFSET - i, Counter())[mode, network] += 1
wrong, missing = [], []
for i, t in tags.items():
    if t.get("type") != "route":
        continue
    if i in lists:
        want = {}
        for mode, n in separate(t):
            if mode not in want or n and RANK.index(n[0]) < RANK.index(want[mode][0]):
                want[mode] = n or ""
        want = Counter(want.items())
    else:
        want = Counter({(t["route"], t.get("network", "")): 1}) if t.get("route") in MODES else Counter()
    if i not in got:
        if want:
            missing.append(i)
    elif got[i] != want:
        wrong.append((i, t["route"], t.get("network"), dict(got[i])))
print(f"{sum(map(len, got.values()))} route rows checked against the tags, {len(wrong)} wrong", *wrong[:10])
print(f"{len(missing)} relations of the extract not imported, {len(lists & set(missing))} of them with a list: {sorted(lists & set(missing))[:20]}")

multiplicity = {i: Counter(m[1:].split("@")[0] for m in ms if m[0] == "w") for i, _, ms, _ in relations(opl) if i in lists}
for t in ("osm_route_members", "osm_route_members_gen1", "osm_route_members_gen0"):
    rows = query(patch, f"SELECT osm_id, member, count(*) FROM {t} WHERE type = 1 AND osm_id = ANY(%s) GROUP BY 1, 2", ([OFFSET - i for i in lists],))
    extra = [r for r in rows if r[2] != multiplicity[OFFSET - r[0]][str(abs(r[1]))]]
    print(f"{t}: {len(rows)} member ways of relations with lists, {len(extra)} with more or fewer rows than memberships", *extra[:5])
    bad += len(extra)
sys.exit(bool(bad or wrong))
