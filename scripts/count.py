#!/usr/bin/env python3
"""count.py <limit.geojson>: route relations with a list in `route`, from a copy of the
planet (https://qlever.dev), worldwide and centred in Freemap's area. Then all relations
with several networks for one kind of route, whatever their `route`, from Taginfo."""
import json
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter

MODES = "hiking|foot|bicycle|mtb|horse|ski|piste|running"
QUERY = f"""
PREFIX osmkey: <https://www.openstreetmap.org/wiki/Key:>
PREFIX geof: <http://www.opengis.net/def/function/geosparql/>
PREFIX geo: <http://www.opengis.net/ont/geosparql#>
SELECT ?r ?route ?network ?c WHERE {{
  ?r a <https://www.openstreetmap.org/relation> ; osmkey:type "route" ; osmkey:route ?route .
  FILTER REGEX(?route, "({MODES}).*;|;.*({MODES})")
  OPTIONAL {{ ?r osmkey:network ?network }}
  ?r geo:hasGeometry/geo:asWKT ?g . BIND(geof:centroid(?g) AS ?c)
}}"""



def fetch(url, data=None, **headers):
    request = urllib.request.Request(url, data, {"User-Agent": "osm-tag-research", **headers})
    return json.load(urllib.request.urlopen(request, timeout=120))


rows = fetch("https://qlever.dev/api/osm-planet", urllib.parse.urlencode({"query": QUERY}).encode(),
             Accept="application/sparql-results+json")["results"]["bindings"]
features = json.load(open(sys.argv[1]))
polygons = []
for f in features.get("features", [features]):
    g = f.get("geometry", f)
    polygons += g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]


def inside(x, y):
    hit = False
    for ring, *_ in polygons:
        for (a, b), (c, d) in zip(ring, ring[1:]):
            if (b > y) != (d > y) and x < (c - a) * (y - b) / (d - b) + a:
                hit = not hit
    return hit


tokens = lambda v: [t.strip() for t in v.split(";") if t.strip()]
found = {r["r"]["value"]: r for r in rows if set(tokens(r["route"]["value"])) & set(MODES.split("|"))}
here = [r for r in found.values() if inside(*map(float, re.search(r"\(([-\d.]+) ([-\d.]+)\)", r["c"]["value"]).groups()))]
print(f"{len(found)} relations worldwide with a list that has a mapped kind of route")
print(f"{len(here)} of them centred in {sys.argv[1].split('/')[-1]}, {sum(';' in r.get('network', {}).get('value', '') for r in here)} of those with a list of networks")
print(f"{sum(len(set(t)) < len(t) for t in (tokens(r['route']['value']) for r in found.values()))} worldwide repeat a value")
print("most common in the area:", *(f"{v} ({n})" for v, n in Counter(r["route"]["value"] for r in here).most_common(6)))

values, page = [], None
while page is None or len(values) < page["total"]:
    page = fetch("https://taginfo.openstreetmap.org/api/4/key/values?" + urllib.parse.urlencode(
        {"key": "network", "filter": "relations", "query": ";", "sortname": "count", "sortorder": "desc", "rp": 999, "page": len(values) // 999 + 1}))
    values += page["data"]
assert len({v["value"] for v in values}) == page["total"], "a value was missed or repeated between pages"
print(f"\nAll {len(values)} different lists in `network` on relations of any kind, Taginfo {page['data_until'][:10]}:")
for kind, letter in (("walking", "w"), ("cycling", "c"), ("riding", "h")):
    several = {v["value"]: v["count"] for v in values if len({t for t in tokens(v["value"]) if re.fullmatch(f"[inrl]{letter}n", t)}) > 1}
    print(f"{sum(several.values())} relations with several {kind} networks", *(f"{v} ({n})" for v, n in several.items()))
