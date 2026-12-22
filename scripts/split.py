#!/usr/bin/env python3
"""split.py < all.opl > split.opl: replaces each relation with lists by the equivalent
separate relations, with made-up ids, and leaves the other relations as they are."""
import sys

from lib import is_list, relations, separate

new = 90_000_000_000
later = []
for rid, tags, members, line in relations("/dev/stdin"):
    if not is_list(tags):
        sys.stdout.write(line)
        continue
    fields = line.rstrip("\n").split(" ")
    at = next(i for i, f in enumerate(fields) if f[0] == "T")
    rest = [t for t in fields[at][1:].split(",") if t.split("=", 1)[0] not in ("route", "network")]
    for mode, network in separate(tags):
        new += 1
        own = [f"route={mode}"] + ([f"network={network}"] if network else [])
        later.append(" ".join([f"r{new}", *fields[1:at], "T" + ",".join(rest + own), *fields[at + 1:]]) + "\n")
sys.stdout.writelines(later)
