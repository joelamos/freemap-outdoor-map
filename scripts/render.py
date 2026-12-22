#!/usr/bin/env python3
"""What the renderer draws and how long it takes, for two databases side by side.

render.py tiles <db a> <port a> <db b> <port b> <with|without> <per zoom> [may differ]
    Compares the PNG bytes of tiles with, or without, a relation with lists near them.
    Fails on a difference, except on the whole map at the zooms that may differ, or
    anywhere with `any`.
render.py export <port a> <port b> <db> <relation or lat,lon> <zoom>
    Compares map exports with a legend, which reads route labels by kind.
render.py sql <db a> <port a> <db b> <port b> <repeats> <out>
    Captures the queries on the route tables as the renderer sends them, saves their
    plans and times them alternately.
render.py bench <db a> <port a> <db b> <port b> <repeats> <out>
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
    mine = "m.osm_id IN (SELECT unnest(%(ids)s::bigint[]))"
    far = "" if with_lists else f"""WHERE NOT EXISTS (SELECT 1 FROM osm_route_members m WHERE {mine} AND m.geometry &&
        ST_Expand(ST_MakeEnvelope(x * {size} - {WORLD}, {WORLD} - (y + 1) * {size}, (x + 1) * {size} - {WORLD}, {WORLD} - y * {size}, 3857), {size * 8.1}))"""
    return query(db, f"""
        SELECT x, y FROM (
            SELECT floor((ST_X(p) + {WORLD}) / {size})::int AS x, floor(({WORLD} - ST_Y(p)) / {size})::int AS y, count(*) AS n
            FROM (SELECT {'(ST_DumpPoints(m.geometry)).geom' if with_lists else 'ST_PointN(m.geometry, 1)'} AS p
                  FROM osm_route_members m WHERE m.type = 1 AND {mine if with_lists else 'true'}) AS points
            GROUP BY 1, 2
        ) AS t {far}
        ORDER BY {'n DESC, ' if busiest else ''}hashint8(x::bigint * 1000003 + y) LIMIT %(limit)s""", {"ids": LIST_IDS, "limit": limit})


def centre(db, target):
    """The tile-picking point: given, or on the relation, nearest to its middle."""
    if "," in target:
        return tuple(map(float, target.split(",")))
    return query(db, """SELECT ST_Y(p), ST_X(p) FROM (SELECT ST_Transform(ST_ClosestPoint(g, ST_Centroid(g)), 4326) AS p
        FROM (SELECT ST_Collect(geometry) AS g FROM osm_route_members WHERE type = 1 AND osm_id = %s) AS r) AS c""", (OFFSET - int(target),))[0]


def tiles(db_a, port_a, db_b, port_b, which, limit, *may_differ):
    failed = unexpected = 0
    for variant in ("/routes", ""):
        for z in ZOOMS:
            jobs = windows(db_b, z, which == "with", int(limit))
            if not jobs:
                continue
            with ThreadPoolExecutor(2) as pool:
                a, b = (pool.submit(lambda p: [get(p, variant, z, *j) for j in jobs], p) for p in (port_a, port_b))
                differ = [j for j, p, q in zip(jobs, a.result(), b.result()) if p != q]
            failed += len(differ)
            if "any" not in may_differ and (variant or str(z) not in may_differ):
                unexpected += len(differ)
            print(f"{'routes only' if variant else 'whole map  '} z{z}: {len(jobs) - len(differ)} of {len(jobs)} tiles identical"
                  + (f", differing: {' '.join(f'{x}/{y}' for x, y in differ[:4])}" if differ else ""), flush=True)
    print(f"{failed} tiles differ between {db_a} and {db_b} ({which} a relation with lists nearby), {unexpected} of them unexpectedly")
    sys.exit(unexpected > 0)


def export(port_a, port_b, db, target, z):
    """The legend lists the features in the picture and labels them with the refs by kind."""
    x, y = tile_of(*centre(db, target), int(z))
    n = 2 ** int(z)
    lonw, lone = (x - 1) / n * 360 - 180, (x + 2) / n * 360 - 180
    lats = [math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * v / n)))) for v in (y + 2, y - 1)]
    results = []
    for port in (port_a, port_b):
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
        results.append(urllib.request.urlopen(f"{base}?token={token}", timeout=300).read())
        open(f"out/export-{port}.png", "wb").write(results[-1])
    print(f"exports with a legend of {len(items)} possible items: {'identical' if results[0] == results[1] else 'DIFFERENT'}, {len(results[0])} bytes")
    sys.exit(results[0] != results[1])


def quartiles(v):
    q = st.quantiles(v, n=4)
    return f"{q[1]:8.2f} ms [{q[0]:.2f}-{q[2]:.2f}]"


def report(name, a, b):
    print(f"{name:<42} upstream {quartiles(a)}  patch {quartiles(b)}  {(st.median(b) / st.median(a) - 1) * 100:+6.1f}%", flush=True)


def places(db_a, db_b):
    for z in ZOOMS:
        for label, with_lists in (("lists", True), ("control", False)):
            for x, y in windows(db_b, z, with_lists, 1, busiest=True):
                yield label, z, x, y


def capture(port, z, x, y):
    """The statements on the route tables behind one tile, with their parameters."""
    since = query("postgres", "SELECT to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"')")[0][0]
    get(port, "", z, x, y)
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
            kind = "roads" if "tracktype" in sql else "labels" if is_label(params, z) else "marking"
            out.append((kind, sql))
    return sorted(out)


def is_label(params, z):
    # labels are read 2048 px around the tile, markings 512 px
    return float(params["5"]) / (2 * WORLD / 2**z / 256) > 1000


def sql(db_a, port_a, db_b, port_b, repeats, out):
    query("postgres", "ALTER DATABASE \"%s\" SET log_statement = 'all'" % db_b)
    subprocess.run(["docker", "restart", "render-patch"], check=True, capture_output=True)
    time.sleep(5)
    captured = [(label, z, x, y, capture(port_b, z, x, y)) for label, z, x, y in list(places(db_a, db_b))]
    query("postgres", 'ALTER DATABASE "%s" RESET log_statement' % db_b)
    subprocess.run(["docker", "restart", "render-patch"], check=True, capture_output=True)
    time.sleep(5)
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


def bench(db_a, port_a, db_b, port_b, repeats, out):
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
        report(f"{label} z{z} {x}/{y}", *times)
        raw[f"{label} z{z}"] = {"tile": [x, y], "upstream": times[0], "patch": times[1]}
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
    {f.__name__: f for f in (tiles, export, sql, bench, picture)}[sys.argv[1]](*sys.argv[2:])
