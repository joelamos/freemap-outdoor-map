#!/usr/bin/env python3
"""compare.py [--round] <base db> <patch db> [relations.opl]

1. Compares every imported table of the two databases, row for row, without imposm's
   serial `id`: row count and an order-independent sum of 64-bit row hashes. The importer
   doesn't always write the rings of a multipolygon in the same order, so a table that
   differs is compared again with normalized geometries.
   --round compares coordinates to 10 cm: the importer's cache rounds them by about
   1 mm, which a diff update skips.
2. Checks every route relation of the extract against the rules, worked out here from
   its tags without imposm, and that only relations with lists differ.
"""
import re
import sys
from collections import Counter

from lib import MODES, OFFSET, is_list, query, relations, separate

args = [a for a in sys.argv[1:] if a != "--round"]
base, patch, opl = (args + [None])[:3]


def columns(db, table, normalize=False):
    geometry = "ST_SnapToGrid(%I, 0.1)" if "--round" in sys.argv else "%I"
    if normalize:
        geometry = f"ST_Normalize({geometry})"
    column = f"CASE WHEN format_type(atttypid, NULL) LIKE '%geometry%' THEN format('{geometry}', attname) ELSE quote_ident(attname) END"
    return ",".join(c for c, in query(db, f"""SELECT {column} FROM pg_attribute WHERE attrelid = 'public.{table}'::regclass
        AND attnum > 0 AND NOT attisdropped AND attname <> 'id' ORDER BY attnum"""))


tables = [t for t, in query(base, "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r' AND relname LIKE 'osm\\_%' ORDER BY 1")]
same, total, normalized, differ = 0, 0, [], []
for t in tables:
    for normalize in (False, True):
        cols = columns(base, t, normalize)
        assert cols == columns(patch, t, normalize), t
        sql = f"SELECT count(*), coalesce(sum(hashtextextended(ROW({cols})::text, 0)::numeric), 0) FROM {t}"
        a, b = query(base, sql)[0], query(patch, sql)[0]
        if a == b:
            break
    total += a[0]
    if a != b:
        differ.append((t, cols, a[0], b[0]))
    elif normalize:
        normalized.append(t)
    else:
        same += 1
print(f"{same} of {len(tables)} tables identical, {len(normalized)} more with the rings in another order{': ' if normalized else ''}{', '.join(normalized)}; {total} rows in all tables upstream")


def only_points(t, limit=5):
    """Print rows of `t` that only one side has, column by column. Whether they're all
    points on multipolygons in osm_pois that differ in nothing but their place: the importer
    adds the polygons of a multipolygon in random order, and the point can depend on it
    (see repeat.sh). Nothing else may differ."""
    names = [c for c, in query(base, f"SELECT attname FROM pg_attribute WHERE attrelid = 'public.{t}'::regclass AND attnum > 0 AND NOT attisdropped AND attname <> 'id' ORDER BY attnum")]
    cols = columns(base, t, True)
    sums = [dict(query(db, f"SELECT abs(osm_id) % 100003, sum(hashtextextended(ROW({cols})::text, 0)::numeric) FROM {t} GROUP BY 1")) for db in (base, patch)]
    off = [k for k in sums[0].keys() | sums[1].keys() if sums[0].get(k) != sums[1].get(k)]
    text = ",".join(f"ST_AsText({c}, 15)" if c.startswith("ST_") else f"{c}::text" for c in re.split(r",(?![^(]*\))", cols))
    a, b = (Counter(query(db, f"SELECT {text} FROM {t} WHERE abs(osm_id) %% 100003 = ANY(%s)", (off[:1000],))) for db in (base, patch))
    counts = sum((a - b).values()), sum((b - a).values())
    pairs = list(zip(sorted((a - b).elements(), key=str), sorted((b - a).elements(), key=str)))
    print(f"  {counts[0]} rows only in the first, {counts[1]} only in the second")
    for x, y in pairs[:limit]:
        print(f"  osm_id {x[names.index('osm_id')]}: " + "; ".join(f"{n} {str(u)[:150]} -> {str(v)[:150]}" for n, u, v in zip(names, x, y) if u != v))
    return t == "osm_pois" and len(off) <= 1000 and counts[0] == counts[1] and all(
        int(x[names.index("osm_id")]) <= OFFSET and {n for n, u, v in zip(names, x, y) if u != v} == {"geometry"} for x, y in pairs)


LIMITS = {"gen1": ("", 50000), "gen0": ("_gen1", 500000)}  # source and smallest area in mapping.yaml


def simplified(t, na, nb):
    """Whether `t` holds the same simplified polygons, apart from multipolygons: simplifying
    keeps the first point of a ring, so a ring that starts elsewhere gives another shape.
    Polygons from single ways must be identical. The multipolygons must be the same ones,
    with the same total area within 0.01%. One may only be missing on one side if the shape
    it was simplified from is at the size limit. See repeat.sh for how much this varies."""
    rows = f"SELECT count(*), coalesce(sum(hashtextextended(ROW({columns(base, t)})::text, 0)::numeric), 0) FROM {t} WHERE osm_id > {OFFSET}"
    ways = [query(db, rows)[0] for db in (base, patch)]
    areas = [query(db, f"SELECT coalesce(sum(ST_Area(geometry)), 0) FROM {t} WHERE osm_id <= {OFFSET}")[0][0] for db in (base, patch)]
    print(f"{t}: {na} -> {nb} rows; {ways[0][0]} from single ways, {'identical' if ways[0] == ways[1] else 'DIFFERENT'}; total area of the others {(areas[1] / areas[0] - 1) * 100 if areas[0] else 0:+.5f}%")
    ids = [Counter(dict(query(db, f"SELECT osm_id, count(*) FROM {t} WHERE osm_id <= {OFFSET} GROUP BY 1"))) for db in (base, patch)]
    source, smallest = LIMITS[t[-4:]]
    fine = ways[0] == ways[1]
    for i in sorted(((ids[0] - ids[1]) + (ids[1] - ids[0])).keys()):
        near = [min((a for a, in query(db, f"SELECT ST_Area(geometry) FROM {t[:-5]}{source} WHERE osm_id = %s", (i,))), key=lambda a: abs(a - smallest), default=0) for db in (base, patch)]
        fine &= all(abs(a / smallest - 1) < 1e-2 for a in near) and (near[0] > smallest) != (near[1] > smallest)
        print(f"  osm_id {i}: {ids[0][i]} -> {ids[1][i]} rows; {near[0]:.1f} -> {near[1]:.1f} m² before this simplification, and the limit is {smallest}")
        for side, a in enumerate(near):
            areas[side] -= a if ids[side][i] > ids[1 - side][i] else 0
    return fine and abs(areas[1] - areas[0]) <= areas[0] * 1e-4


POLYGONS = re.compile(r"osm_(landcovers|waterareas)_gen[01]")
if not opl:
    bad = 0
    for t, _, na, nb in differ:
        if POLYGONS.fullmatch(t):
            bad += not simplified(t, na, nb)
        else:
            print(f"{t}: {na} -> {nb} rows")
            bad += not only_points(t)
    sys.exit(bool(bad))

tags = {i: t for i, t, _, _ in relations(opl)}
lists = {i for i, t in tags.items() if is_list(t)}
print(f"{sum(t.get('type') == 'route' and t.get('route') in MODES for t in tags.values())} relations with a single mapped route value, {len(lists)} with a list")
bad = 0
for t, cols, na, nb in differ:
    if POLYGONS.fullmatch(t):
        bad += not simplified(t, na, nb)
        continue
    if not t.startswith("osm_route"):
        print(f"{t}: {na} -> {nb} rows")
        bad += not only_points(t)
        continue
    each = f"SELECT osm_id, count(*), sum(hashtextextended(ROW({cols})::text, 0)::numeric) FROM {t} GROUP BY 1"
    a, b = ({OFFSET - i: rest for i, *rest in query(db, each)} for db in (base, patch))
    changed = {i for i in a.keys() | b.keys() if a.get(i) != b.get(i)}
    print(f"{t}: {na} -> {nb} rows; {len(changed)} relations differ, {len(changed - lists)} of them without a list")
    bad += len(changed - lists)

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
# imposm skips a relation when the extract lacks one of its ways, and with -limitto also
# when it lacks the first node or way among its members.
present = set(open("work/ways.txt").read().split()) | set(open("work/nodes.txt").read().split())
cut = set()
for i, _, ms, _ in relations(opl):
    ms = [m.split("@")[0] for m in ms if m[0] in "nw"]
    if any(m not in present for m in ms[:1] + [m for m in ms if m[0] == "w"]):
        cut.add(i)
print(f"{len(missing)} relations not imported ({len(lists & set(missing))} with a list), {len(set(missing) - cut)} of them although the extract has their ways and first member", *sorted(set(missing) - cut)[:10])
bad += len(set(missing) - cut)

multiplicity = Counter((OFFSET - i, m[1:].split("@")[0]) for i, _, ms, _ in relations(opl) if i in lists and i in got for m in ms if m[0] == "w")
for t in ("osm_route_members", "osm_route_members_gen1", "osm_route_members_gen0"):
    rows = {(i, str(abs(m))): n for i, m, n in query(patch, f"SELECT osm_id, member, count(*) FROM {t} WHERE type = 1 AND osm_id = ANY(%s) GROUP BY 1, 2", ([OFFSET - i for i in lists],))}
    off = [k for k in rows.keys() | multiplicity.keys() if rows.get(k) != multiplicity.get(k)]
    print(f"{t}: {len(multiplicity)} member ways of relations with lists, {len(off)} missing or with more or fewer rows than memberships", *off[:5])
    bad += len(off)
sys.exit(bool(bad or wrong))
