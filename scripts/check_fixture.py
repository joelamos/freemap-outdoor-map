#!/usr/bin/env python3
"""check_fixture.py <db with lists> <db with separate relations>

Checks each case of fixture.py: the relation with lists must have the same routes as
the equivalent separate relations (the widest network where a mode has several), and
one row per member way in `osm_route_members` and both generalized tables. Relations
with single values must have the same rows in both databases. The importer keeps a
repeated value, whose second row the renderer groups away; that is only noted here.
"""
import sys
from collections import Counter

from fixture import CASES, SINGLE
from lib import MODES, query

RANK = "inrl"


def rows(db, sql):
    out = {}
    for ref, *row in query(db, sql):
        out.setdefault(int(ref), Counter())[tuple(row)] += 1
    return out


ROUTES = 'SELECT ref, type, network, name, colour, state, "osmc:symbol", operator, piste_type FROM osm_routes'
MEMBERS = "SELECT ref, count(*) FROM {} m JOIN (SELECT DISTINCT osm_id, ref FROM osm_routes) r USING (osm_id) GROUP BY ref, member"
lists, separate = sys.argv[1:3]
got, want = rows(lists, ROUTES), rows(separate, ROUTES)
members = {t: rows(lists, MEMBERS.format(t)) for t in ("osm_route_members", "osm_route_members_gen1", "osm_route_members_gen0")}

failures = 0
for i, (route, network, pairs) in enumerate(CASES + SINGLE):
    expected = want.get(i, Counter())
    if i < len(CASES):
        widest = {}
        for row in expected:
            best = widest.setdefault(row[0], row)
            if row[1] and (not best[1] or RANK.index(row[1][0]) < RANK.index(best[1][0])):
                widest[row[0]] = row
        expected = Counter(widest.values())
    problems = []
    if set(got.get(i, ())) != set(expected):
        problems.append(f"routes {sorted((r[0], r[1]) for r in got.get(i, Counter()).elements())}, expected {sorted((r[0], r[1]) for r in expected.elements())}")
    elif got.get(i, Counter()) != expected:
        print(f"note route={route!r}: the repeated value has an identical second row in osm_routes")
    for t, m in members.items():
        if m.get(i, Counter()) != (Counter({(1,): 1}) if any(mode in MODES for mode, _ in pairs) else Counter()):
            problems.append(f"{t} has {[n for n, in m.get(i, Counter())]} rows per member")
    if problems:
        failures += 1
        print(f"FAIL route={route!r} network={network!r}: {'; '.join(problems)}")
print(f"{len(CASES) + len(SINGLE) - failures} of {len(CASES) + len(SINGLE)} cases pass ({lists} against {separate})")
sys.exit(failures > 0)
