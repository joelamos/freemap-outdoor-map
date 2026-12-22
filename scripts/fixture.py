#!/usr/bin/env python3
"""fixture.py <out dir>: two OSM files with the same ways, 200 m apart.

lists.osm tags each way's routes as one relation with lists. separate.osm has the
equivalent relations with one value each. CASES says which those are.
"""
import sys
from xml.sax.saxutils import quoteattr

CASES = [
    # route, network -> the equivalent (route, network) pairs. Where one kind of route has
    # several networks, the widest gives the row.
    ("bicycle;foot", "rcn;rwn", [("bicycle", "rcn"), ("foot", "rwn")]),
    ("foot;bicycle", "rcn;rwn", [("bicycle", "rcn"), ("foot", "rwn")]),
    (" mtb ; hiking ", " nwn ; ncn ", [("mtb", "ncn"), ("hiking", "nwn")]),
    ("bicycle;;foot;", ";rcn;;rwn", [("bicycle", "rcn"), ("foot", "rwn")]),
    ("foot;bicycle;foot", "iwn;icn;iwn", [("foot", "iwn"), ("bicycle", "icn")]),
    ("bicycle_road;foot", "rcn;rwn", [("foot", "rwn")]),
    ("bicycle;pub_crawl;foot", "rcn;PTTK;rwn", [("bicycle", "rcn"), ("foot", "rwn")]),
    ("bicycle;foot", "xrcn;rwn_old", [("bicycle", None), ("foot", None)]),
    ("bicycle", "rcn;rwn", [("bicycle", "rcn")]),
    ("hiking", "lcn;iwn", [("hiking", "iwn")]),
    ("bicycle;foot", "rcn", [("bicycle", "rcn"), ("foot", None)]),
    ("bicycle;foot", "rwn", [("bicycle", None), ("foot", "rwn")]),
    ("bicycle;foot", " rwn ", [("bicycle", None), ("foot", "rwn")]),
    ("bicycle;foot", None, [("bicycle", None), ("foot", None)]),
    ("bicycle;foot", "PTTK", [("bicycle", None), ("foot", None)]),
    ("mtb;hiking;horse", "lwn;lcn;lhn", [("mtb", "lcn"), ("hiking", "lwn"), ("horse", "lhn")]),
    ("hiking;bicycle;mtb", "rwn;ncn", [("hiking", "rwn"), ("bicycle", "ncn"), ("mtb", "ncn")]),
    ("hiking;foot;running", "rwn", [("hiking", "rwn"), ("foot", "rwn"), ("running", "rwn")]),
    ("piste;running", "nwn", [("piste", None), ("running", "nwn")]),
    ("hiking;ski", "nwn", [("hiking", "nwn"), ("ski", None)]),
    ("bicycle", "lcn;ncn", [("bicycle", "lcn"), ("bicycle", "ncn")]),
    ("hiking", "rwn;iwn", [("hiking", "rwn"), ("hiking", "iwn")]),
    # `lwn` is a kind of line of its own, so separate `rwn` and `lwn` relations give a solid
    # and a dashed line. A list gives one line, as for `rwn` alone: the one exception.
    ("hiking", "rwn;lwn", [("hiking", "rwn")]),
    # `__any__` is the importer's wildcard, and just another unknown value here.
    ("foot;__any__", "rwn", [("foot", "rwn")]),
    ("bus;tram", "rcn;rwn", []),
    ("bicycle_road", "rcn", []),
]
SINGLE = [(r, n, [(r, n)]) for r in ("hiking", "bicycle", "ski", "horse", "piste", "foot", "mtb", "running")
          for n in (None, "rwn", "ncn", "lwn", "PTTK")]
# Values without a semicolon stay as they are, spaces included.
SINGLE += [(r, n, [(r, n)]) for r, n in ((" foot ", "rwn"), ("foot", " rwn "), ("foot", ""), (" foot ", " rwn "))]
SINGLE += [(" foot ", "rcn;rwn", [(" foot ", "rcn;rwn")])]
COLOURS = ["red", "blue", "green", "yellow", None]


def relations(cases, lists):
    rel = 0
    for i, (route, network, pairs) in enumerate(cases):
        for route, network in [(route, network)] if lists else pairs:
            rel += 1
            yield (i + 1) * 100 + rel % 100, i, route, network


def write(path, lists):
    cases = CASES + SINGLE
    out = ['<?xml version="1.0"?><osm version="0.6">']
    meta = 'version="1" timestamp="2026-01-01T00:00:00Z"'
    for i in range(len(cases)):
        lat = 48.7 + (i % 32) * 0.002
        lon = 19.1 + (i // 32) * 0.03
        for j in range(3):
            out.append(f'<node id="{i * 3 + j + 1}" {meta} lat="{lat + j % 2 * 0.0005:.6f}" lon="{lon + j * 0.01:.6f}"/>')
    for i in range(len(cases)):
        nds = "".join(f'<nd ref="{i * 3 + j + 1}"/>' for j in range(3))
        out.append(f'<way id="{i + 1}" {meta}>{nds}<tag k="highway" v="path"/></way>')
    for rid, i, route, network in relations(cases, lists):
        tags = {"type": "route", "route": route, "network": network, "name": f"Trail {i}", "ref": str(i)}
        colour = COLOURS[i % 5]
        if i % 2:
            tags["colour"] = colour
        elif colour:
            tags["osmc:symbol"] = f"{colour}:white:{colour}_bar"
        out.append(f'<relation id="{rid}" {meta}><member type="way" ref="{i + 1}" role=""/>' + "".join(
            f"<tag k={quoteattr(k)} v={quoteattr(v)}/>" for k, v in tags.items() if v is not None) + "</relation>")
    open(path, "w").write("\n".join(out) + "\n</osm>\n")


if __name__ == "__main__":
    write(f"{sys.argv[1]}/lists.osm", True)
    write(f"{sys.argv[1]}/separate.osm", False)
