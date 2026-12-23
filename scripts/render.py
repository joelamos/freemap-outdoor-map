#!/usr/bin/env python3
"""What the renderer draws and how long it takes, for two databases side by side.

render.py members <db> <port> <schema a> <schema b> <all|ordinary>
    Runs the renderer's own marking, label and legend queries for every route member (a way
    or node) at once and compares each one's colours, offsets and labels. `ordinary` leaves
    out the members of relations with lists.
render.py tiles <port a> <port b> <db> <with|without> <per zoom> [may differ]
    Compares the PNG bytes of tiles with, or without, a relation with lists near them.
    Fails on a difference, except on the whole map at the zooms that may differ, or
    anywhere with `any`.
render.py export <port a> <port b> <db> <relation or lat,lon> <zoom>
    Compares map exports with a legend, which reads route labels by kind.
render.py sql <db a> <port a> <db b> <port b> <repeats> <out>
    Captures the queries on the route tables as the renderer sends them, saves their
    plans and times them alternately.
render.py plans <db a> <db b> <out>
    Runs ANALYZE 20 times on each side and counts the plans of each query that `sql`
    captured. ANALYZE takes a random sample, so the plan can change with the same rows.
render.py bench <db a> <port a> <db b> <port b> <repeats> <out> [name of a]
    Times whole tiles over HTTP alternately.
render.py picture <port a> <port b> <db> <name> <relation or lat,lon> <zoom> <columns> <rows>
"""
import io
import json
import math
import os
import re
import statistics as st
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from lib import OFFSET, WORLD, query, tile_of

ZOOMS = range(9, 17)
LIST_IDS = json.load(open("work/lists.json")) if os.path.exists("work/lists.json") else []


def get(port, variant, z, x, y, scale=1):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{variant}/{z}/{x}/{y}@{scale}x", timeout=300) as r:
        return r.read()


def windows(db, z, with_lists, limit, busiest=False):
    """Tiles with route members of relations with lists, or tiles with other routes and
    no relation with lists within the 2048 px the label query reaches."""
    size = 2 * WORLD / 2**z
    order = f"ORDER BY {'n DESC, ' if busiest else ''}hashint8(x::bigint * 1000003 + y)"
    mine = f"m.osm_id = ANY ('{{{','.join(map(str, LIST_IDS))}}}'::bigint[])"
    near = "false" if with_lists else f"""EXISTS (SELECT 1 FROM lists WHERE box &&
        ST_Expand(ST_MakeEnvelope(x * {size} - {WORLD}, {WORLD} - (y + 1) * {size}, (x + 1) * {size} - {WORLD}, {WORLD} - y * {size}, 3857), {size * 8.1}))"""
    return query(db, f"""
        WITH lists AS MATERIALIZED (SELECT ST_Envelope(m.geometry) AS box FROM osm_route_members m WHERE {mine}),
        candidates AS MATERIALIZED (
            SELECT * FROM (
                SELECT floor((ST_X(p) + {WORLD}) / {size})::int AS x, floor(({WORLD} - ST_Y(p)) / {size})::int AS y, count(*) AS n
                FROM (SELECT {'(ST_DumpPoints(m.geometry)).geom' if with_lists else 'ST_PointN(m.geometry, 1)'} AS p
                      FROM osm_route_members m WHERE m.type = 1 AND {mine if with_lists else 'true'}) AS points
                GROUP BY 1, 2
            ) AS tiles {order} LIMIT {max(limit * 10, 1000)}
        )
        SELECT x, y FROM candidates WHERE NOT {near} {order} LIMIT {limit}""")


def extent(pairs):
    """How much of the tiles changes, and by how much, on a scale of 0 to 255."""
    from PIL import Image, ImageChops
    count, steps = 0, []
    for pair in pairs:
        a, b = (Image.open(io.BytesIO(p)).convert("RGB") for p in pair)
        count += a.width * a.height
        rgb = ImageChops.difference(a, b).tobytes()
        steps += [step for i in range(0, len(rgb), 3) if (step := max(rgb[i:i + 3]))]
    return f"; {len(steps) / count * 100:.2f}% of their pixels, median step {st.median(steps):.0f} of 255, largest {max(steps)}" if steps else ""


def centre(db, target):
    """The tile-picking point: given, or on the relation, nearest to its middle."""
    if "," in target:
        return tuple(map(float, target.split(",")))
    return query(db, """SELECT ST_Y(p), ST_X(p) FROM (SELECT ST_Transform(ST_ClosestPoint(g, ST_Centroid(g)), 4326) AS p
        FROM (SELECT ST_Collect(geometry) AS g FROM osm_route_members WHERE type = 1 AND osm_id = %s) AS r) AS c""", (OFFSET - int(target),))[0]


def tiles(port_a, port_b, db, which, limit, *may_differ):
    failed = unexpected = 0
    for variant in ("/routes", ""):
        for z in ZOOMS:
            jobs = windows(db, z, which == "with", int(limit))
            if not jobs:
                continue
            with ThreadPoolExecutor(2) as pool:
                a, b = (pool.submit(lambda p: [get(p, variant, z, *j) for j in jobs], p) for p in (port_a, port_b))
                changed = {j: (p, q) for j, p, q in zip(jobs, a.result(), b.result()) if p != q}
            differ = list(changed)
            failed += len(differ)
            if "any" not in may_differ and (variant or str(z) not in may_differ):
                unexpected += len(differ)
            print(f"{'routes only' if variant else 'whole map  '} z{z}: {len(jobs) - len(differ)} of {len(jobs)} tiles identical"
                  + (f", differing: {' '.join(f'{x}/{y}' for x, y in differ[:4])}" + (extent(changed.values()) if str(z) in may_differ else "") if differ else ""), flush=True)
    print(f"{failed} tiles differ ({which} a relation with lists nearby), {unexpected} of them unexpectedly")
    sys.exit(unexpected > 0)


def export(port_a, port_b, db, target, z):
    """The legend lists the features in the picture and labels them with the refs by kind."""
    results, items = zip(*(exported(p, db, target, z) for p in (port_a, port_b)))
    print(f"z{z} export around {target} with a legend of {items[0]} possible items: {'identical' if results[0] == results[1] else 'DIFFERENT'}, {len(results[0])} bytes")
    sys.exit(results[0] != results[1])


def exported(port, db, target, z):
    x, y = tile_of(*centre(db, target), int(z))
    n = 2 ** int(z)
    lonw, lone = (x - 1) / n * 360 - 180, (x + 2) / n * 360 - 180
    lats = [math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * v / n)))) for v in (y + 2, y - 1)]
    items = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/legend").read())
    items = items if isinstance(items, list) else items.get("items", [])
    body = {"bbox": [lonw, lats[0], lone, lats[1]], "zoom": int(z), "format": "png", "scale": 2,
            "features": {"layers": ["hikingTrails", "bicycleTrails", "skiTrails", "horseTrails"]},
            "decorations": {"legend": {"title": "Legend", "categories": {i["category"]: i["category"] for i in items},
                                       "items": {i["id"]: i["id"] for i in items}}}}
    base = f"http://127.0.0.1:{port}/export"
    req = urllib.request.Request(base, json.dumps(body).encode(), {"Content-Type": "application/json"})
    token = json.loads(urllib.request.urlopen(req).read())["token"]
    urllib.request.urlopen(urllib.request.Request(f"{base}?token={token}", method="HEAD"), timeout=300)
    return urllib.request.urlopen(f"{base}?token={token}", timeout=300).read(), len(items)


def quartiles(v):
    q = st.quantiles(v, n=4)
    return f"{q[1]:8.2f} ms [{q[0]:.2f}-{q[2]:.2f}]"


def report(name, a, b, of_a="upstream"):
    print(f"{name:<42} {of_a} {quartiles(a)}  patch {quartiles(b)}  {(st.median(b) / st.median(a) - 1) * 100:+6.1f}%", flush=True)


def places(db_a, db_b):
    for z in ZOOMS:
        for label, with_lists in (("lists", True), ("control", False)):
            for x, y in windows(db_b, z, with_lists, 1, busiest=True):
                yield label, z, x, y


def capture(request, z):
    """The statements on the route tables behind one request, with their parameters."""
    since = query("postgres", "SELECT to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"')")[0][0]
    request()
    time.sleep(0.3)
    log = subprocess.run(["docker", "logs", "--since", since, "freemap-db"], capture_output=True, text=True)
    out = []
    entries = re.split(r"\n(?=\d{4}-\d\d-\d\d )", log.stdout + log.stderr)
    for e, detail in zip(entries, entries[1:] + [""]):
        m = re.search(r"LOG:\s+execute [^:]*: (.*)", e, re.S)
        if m and "osm_route" in m[1]:
            sql = m[1]
            params = dict(re.findall(r"\$(\d+) = '([^']*)'", detail))
            sql = re.sub(r"\$(\d+)", lambda p: f"'{params[p[1]]}'::float8", sql)
            kind = "roads" if "tracktype" in sql else "legend" if "AS refs_hiking" in sql else "labels" if is_label(params, z) else "marking"
            out.append((kind, sql))
    return sorted(out)


def is_label(params, z):
    # labels are read 2048 px around the tile, markings 512 px
    return float(params["5"]) / (2 * WORLD / 2**z / 256) > 1000


@contextmanager
def logged(db):
    """PostgreSQL logs the statements of render-patch while this is open."""
    def switch(sql):
        query("postgres", sql)
        subprocess.run(["docker", "restart", "render-patch"], check=True, capture_output=True)
        time.sleep(5)
    switch(f"""ALTER DATABASE "{db}" SET log_statement = 'all'""")
    try:
        yield
    finally:
        switch(f'ALTER DATABASE "{db}" RESET log_statement')


def members(db, port, a, b, which):
    x, y = tile_of(48.7, 19.1, 9)  # any place will do, as the bounds are taken out again
    with logged(db):
        found = {f"z{z}{'+' if z == 12 else ''} marking": s for z in (9, 10, 11, 12)
                 for kind, s in capture(lambda: get(port, "", z, x << z - 9, y << z - 9), z) if kind == "marking"}
        found["z14+ labels"] = dict(capture(lambda: get(port, "", 14, x << 5, y << 5), 14))["labels"]
        found["legend labels"] = dict(capture(lambda: exported(port, db, "48.7,19.1", 14), 14))["legend"]
    skip = "SELECT 0::bigint AS member" if which == "all" else f"SELECT DISTINCT member FROM {b}.osm_route_members WHERE osm_id = ANY ('{{{','.join(map(str, LIST_IDS))}}}'::bigint[])"
    failed = 0
    # Every tile at once: without the bounds. They also leave out members that are relations,
    # as imposm gives those an empty geometry.
    for name, statement in found.items():
        inner = re.search(r"FROM \(\s*SELECT(.*GROUP BY\s+member)\s*\) AS aaa", statement, re.S)[1]
        inner, n = re.subn(r"geometry && ST_Expand\(ST_MakeEnvelope\(.*?3857\), [^)]*\)", "NOT ST_IsEmpty(geometry) AND member NOT IN (SELECT member FROM skip)", inner, flags=re.S)
        assert n == 1, inner
        of = {s: "SELECT member," + re.sub(r"\bosm_route(s|_members(_gen[01])?)\b", rf"{s}.\g<0>", inner) for s in (a, b)}
        # `member` holds node and way ids. Where a node and a way with the same id are both route
        # members, the query puts them in one group and takes the geometry that comes first. Only
        # that is let through: both sides must have the same geometries to choose from.
        table = re.search(r"osm_route_members(_gen[01])?", inner)[0]
        rest = {s: re.search(r"FROM\s+\w+[.]osm_route_members.*(?=GROUP BY)", of[s], re.S)[0] for s in (a, b)}
        choices = {s: f"""SELECT member, array_agg(DISTINCT {table}.type::text || ':' || encode(ST_AsEWKB(geometry), 'hex')) AS c
            {rest[s]} AND member IN (SELECT member FROM d) GROUP BY member""" for s in (a, b)}
        rows = query(db, f"""WITH skip AS MATERIALIZED ({skip}), a AS MATERIALIZED ({of[a]}), b AS MATERIALIZED ({of[b]}),
            d AS MATERIALIZED (
                SELECT coalesce(a.member, b.member) AS member, coalesce(to_jsonb(a) - 'geometry' = to_jsonb(b) - 'geometry', false) AS same,
                       encode(ST_AsEWKB(a.geometry), 'hex') AS ga, encode(ST_AsEWKB(b.geometry), 'hex') AS gb
                FROM a FULL JOIN b ON a.member = b.member WHERE a IS DISTINCT FROM b),
            ca AS ({choices[a]}), cb AS ({choices[b]})
            SELECT (SELECT count(*) FROM a), (SELECT count(*) FROM b), d.*, ca.c, cb.c
            FROM (VALUES (1)) AS one LEFT JOIN d ON true LEFT JOIN ca ON ca.member = d.member LEFT JOIN cb ON cb.member = d.member""")
        na, nb = rows[0][:2]
        differ = [r[2:] for r in rows if r[2] is not None]
        clash = []
        for member, same, ga, gb, ca, cb in differ:
            kinds = dict(reversed(c.split(":")) for c in ca or [])  # geometry -> type of member
            if same and ca == cb and set(kinds.values()) == {"0", "1"} and ga in kinds and gb in kinds:
                clash.append(member)
        failed += len(differ) - len(clash)
        print(f"{name:<14} {na} members, " + "; ".join(filter(None, [
            "" if differ or na != nb else "identical",
            f"{len(clash)} with the same routes and labels, but the other of the two geometries of a node and a way that share an id ({' '.join(map(str, clash[:5]))})" if clash else "",
            f"DIFFERENT: {len(differ) - len(clash)}, such as {[m for m, *_ in differ if m not in clash][:5]}; {nb} members in the other" if len(differ) > len(clash) else ""])), flush=True)
    sys.exit(failed > 0)


def sql(db_a, port_a, db_b, port_b, repeats, out):
    with logged(db_b):
        captured = [(label, z, x, y, capture(lambda: get(port_b, "", z, x, y), z)) for label, z, x, y in list(places(db_a, db_b))]
    import psycopg2
    conns = [psycopg2.connect(host="127.0.0.1", user="postgres", dbname=d) for d in (db_a, db_b)]
    curs = [c.cursor() for c in conns]
    raw = {}
    with open(f"{out}-plans.txt", "w") as plans:
        for label, z, x, y, statements in captured:
            for kind, statement in statements:
                name = f"{label} z{z} {kind}"
                rows, times = [], ([], [])
                for cur, side in zip(curs, ("upstream", "patch")):
                    cur.execute("EXPLAIN (ANALYZE, BUFFERS) " + statement)
                    plans.write(f"== {name} ({x}/{y}), {side}\n" + "\n".join(r for r, in cur.fetchall()) + "\n\n")
                    cur.execute(statement)
                    rows.append(len(cur.fetchall()))
                for i in range(int(repeats)):
                    for s in ((0, 1) if i % 2 else (1, 0)):
                        t = time.perf_counter()
                        curs[s].execute(statement)
                        curs[s].fetchall()
                        times[s].append((time.perf_counter() - t) * 1000)
                report(f"{name}, {rows[0]} -> {rows[1]} rows", *times)
                raw[name] = {"rows": rows, "upstream": times[0], "patch": times[1]}
    json.dump(raw, open(f"{out}-sql.json", "w"))
    json.dump([(f"{label} z{z} {kind}", s) for label, z, _, _, found in captured for kind, s in found], open("work/statements.json", "w"))


def plans(db_a, db_b, out):
    import psycopg2
    statements, rounds = json.load(open("work/statements.json")), 20
    seen = {}
    for side, db in enumerate((db_a, db_b)):
        conn = psycopg2.connect(host="127.0.0.1", user="postgres", dbname=db)
        conn.autocommit = True
        cur = conn.cursor()
        for _ in range(rounds):
            cur.execute("ANALYZE osm_routes, osm_route_members, osm_route_members_gen1, osm_route_members_gen0, osm_roads")
            for name, statement in statements:
                cur.execute("EXPLAIN " + statement)
                shape = "\n".join(re.sub(r"  \(cost=.*", "", line) for line, in cur.fetchall() if "(cost=" in line)
                seen.setdefault(name, {}).setdefault(shape, [0, 0])[side] += 1
        conn.close()
    varied = {name: shapes for name, shapes in seen.items() if len(shapes) > 1}
    print(f"{len(seen) - len(varied)} of {len(seen)} queries always have one plan, the same on both sides")
    with open(f"{out}-shapes.txt", "w") as f:
        for name, shapes in varied.items():
            ranked = sorted(shapes.items(), key=lambda s: -sum(s[1]))
            print(f"  {name}: " + ", ".join(f"plan {chr(65 + i)} {a} times upstream and {b} with the patch" for i, (_, (a, b)) in enumerate(ranked)))
            for i, (shape, _) in enumerate(ranked):
                f.write(f"== {name}, plan {chr(65 + i)}\n{shape}\n\n")


def bench(db_a, port_a, db_b, port_b, repeats, out, of_a="upstream"):
    raw = {}
    for label, z, x, y in places(db_a, db_b):
        times = ([], [])
        for p in (port_a, port_b, port_a, port_b):
            get(p, "", z, x, y)
        for i in range(int(repeats)):
            for s in ((0, 1) if i % 2 else (1, 0)):
                t = time.perf_counter()
                get((port_a, port_b)[s], "", z, x, y)
                times[s].append((time.perf_counter() - t) * 1000)
        report(f"{label} z{z} {x}/{y}", *times, of_a)
        raw[f"{label} z{z}"] = {"tile": [x, y], of_a: times[0], "patch": times[1]}
    json.dump(raw, open(f"{out}-tiles.json", "w"))


def picture(port_a, port_b, db, name, target, z, cols, rows):
    from PIL import Image
    lat, lon = centre(db, target)
    if lat is None:
        return print(f"{name}: relation {target} isn't in the database")
    print(f"{name}: {lat:.4f}, {lon:.4f}, z{z}")
    x0, y0 = tile_of(lat, lon, int(z))
    cols, rows = int(cols), int(rows)
    for port, side in ((port_a, "upstream"), (port_b, "patch")):
        im = Image.new("RGB", (512 * cols, 512 * rows))
        for i in range(cols):
            for j in range(rows):
                tile = get(port, "", int(z), x0 - cols // 2 + i, y0 - rows // 2 + j, 2)
                im.paste(Image.open(io.BytesIO(tile)).convert("RGB"), (512 * i, 512 * j))
        im.save(f"out/{name}-z{z}-{side}.png", optimize=True)


if __name__ == "__main__":
    {f.__name__: f for f in (members, tiles, export, sql, plans, bench, picture)}[sys.argv[1]](*sys.argv[2:])
