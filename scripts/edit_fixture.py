#!/usr/bin/env python3
"""edit_fixture.py <lists.osm> <edited.osm>: the edits a diff update has to follow."""
import re
import sys

s = open(sys.argv[1]).read()


def relation(rid, change):
    """Rewrites a relation, or drops it where `change` returns nothing."""
    global s
    m = re.search(rf'<relation id="{rid}" version="1".*?</relation>\n?', s)
    new = change(m[0])
    s = s[: m.start()] + (new.replace('version="1"', 'version="2"', 1) if new else "") + s[m.end():]


def tag(key, value):
    return lambda r: re.sub(rf'<tag k="{key}" v="[^"]*"/>', f'<tag k="{key}" v="{value}"/>', r)


relation(101, tag("network", "ncn;rwn"))  # one network of a list changes
relation(202, lambda r: None)  # a relation with lists is deleted
relation(505, tag("route", "foot;bicycle"))  # a repeated value goes
relation(606, tag("route", "foot;foot;bicycle;foot"))  # and appears
relation(909, tag("route", "bicycle;foot"))  # a single value becomes a list
relation(1616, tag("route", "hiking"))  # a list becomes a single value
relation(1212, tag("route", "bicycle;__any__"))  # the importer's wildcard appears
relation(2727, tag("route", "hiking;mtb;horse"))
# only the geometry of a member of relation 303 changes
s = re.sub(r'(<node id="8") version="1"( timestamp="[^"]*") lat="[^"]*"', r'\1 version="2"\2 lat="48.7049"', s)
s = s.replace("</osm>", '<relation id="9001" version="1" timestamp="2026-01-01T00:00:00Z"><member type="way" ref="1" role=""/>'
              '<tag k="type" v="route"/><tag k="route" v="foot;bicycle;horse"/><tag k="network" v="rwn;rcn;lhn"/>'
              '<tag k="name" v="New"/><tag k="ref" v="900"/></relation>\n</osm>')
open(sys.argv[2], "w").write(s)
