import math
import re

import psycopg2

MODES = ("hiking", "bicycle", "ski", "horse", "piste", "foot", "mtb", "running")
OFFSET = -10**17  # imposm's id for relation n is OFFSET - n
WORLD = 20037508.342789244


def query(db, sql, args=None):
    conn = psycopg2.connect(host="127.0.0.1", user="postgres", dbname=db)
    try:
        with conn, conn.cursor() as cur:
            cur.execute(sql, args)
            return cur.fetchall() if cur.description else None
    finally:
        conn.close()


def unescape(s):
    return re.sub(r"%([0-9a-f]+)%", lambda m: chr(int(m[1], 16)), s)


def relations(opl):
    """(id, tags, member list, line) of every relation in an OPL file."""
    for line in open(opl):
        fields = line.rstrip("\n").split(" ")
        tags = next(f for f in fields if f[0] == "T")[1:]
        members = next(f for f in fields if f[0] == "M")[1:]
        yield (int(fields[0][1:]),
               dict(map(unescape, t.split("=", 1)) for t in tags.split(",")) if tags else {},
               members.split(",") if members else [], line)


def tokens(value):
    """The distinct trimmed values of a list, in order. Without a semicolon, the value as it is."""
    return list(dict.fromkeys(t for t in (v.strip() for v in value.split(";")) if t)) if ";" in value else [value]


def is_list(tags):
    return tags.get("type") == "route" and (";" in tags.get("route", "") or ";" in tags.get("network", "")) \
        and any(m in tokens(tags.get("route", "")) for m in MODES)


def separate(tags):
    """The (route, network) pairs of the relations equivalent to one with lists."""
    kind = {"hiking": "w", "foot": "w", "running": "w", "bicycle": "c", "mtb": "c", "horse": "h"}
    for mode in tokens(tags["route"]):
        if mode in MODES:
            own = [n for n in tokens(tags.get("network", "") + ";") if mode in kind and re.fullmatch(f"[inrl]{kind[mode]}n", n)]
            yield from ((mode, n) for n in own or [None])


def tile_of(lat, lon, z):
    n = 2 ** z
    return int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
