# Semicolon lists in route relations: tests and measurements

This branch compares two commits that differ only in `mapping.yaml`. They're pinned in [versions.sh](versions.sh), along with the commit of [Freemap's imposm3 fork](https://github.com/FreemapSlovakia/imposm3) that imports the data. Nothing here is meant to be merged.

Both databases exist side by side in every run, so tables, tiles and timings are compared directly.

## Results

The raw output of every run is in [results](results). Germany's comes from [several earlier jobs](#germany).

### Lists against separate relations

Each relation with lists was replaced by the equivalent separate relations, one for each kind of route, and imported with the upstream mapping. The renderer's own marking, label and legend queries then ran over every route member (way or node) at once, and sampled tiles were compared byte for byte.

| Extract | Relations with lists | Members compared | Different | Tile pairs | Different |
| --- | ---: | ---: | ---: | ---: | --- |
| Durham | 17 | 4,329 | 0 | 548 | z12 base map only |
| Denmark | 4 | 80,723 | 0 | 1,024 | z12 base map only |
| Germany | 34 | 1,986,346 | 0\* | 1,810 | z12 base map only |

\* At z11, one of them had the same colours, offsets and labels but another geometry, for a reason that has nothing to do with lists: see [Repeated values](#repeated-values).

[Made-up relations](results/fixture.txt) cover 26 kinds of list, such as spaces, empty, repeated and unknown values in any order, and 45 single values, some with stray spaces. All 71 pass with the patch. With the upstream mapping, 24 of them fail.

A list differs from separate relations in two ways:

- **At z12, the base map draws a road once for each route relation it belongs to.** That happens today with separate relations. A relation with lists is one relation, so its roads are drawn once.
- **`route=hiking` with `network=rwn;lwn` gives one line, as for `rwn` alone.** `lwn` is a kind of line of its own, so separate relations give a solid line and a dashed one next to it. On 22 December 2026, none of the 1,257 different lists in `network` on relations had several walking or riding networks. 13 relations had two cycling networks, which look the same either way ([counts](results/counts.txt)).

### Everything else

| Extract | Members outside those relations | Different | Tile pairs away from them | Different |
| --- | ---: | ---: | ---: | ---: |
| Slovakia (no relations with lists) | 100,177 | 0 | 4,652 | 0 |
| Durham | 3,992 | 0 | 304 | 0 |
| Denmark | 80,311 | 0 | 1,666 | 0 |
| Germany | 1,984,826 | 0 | 3,616 | 0 |

All other tables have the same rows, apart from differences that two imports with the *same* mapping have too:

- The importer writes the polygons of a multipolygon in random order. Tables that differ are compared again with normalized geometries.
- The point on a multipolygon in `osm_pois` can depend on that order. [compare.py](scripts/compare.py) names each one that differs, and lets nothing but its place differ.
- Simplifying keeps the first point of a ring, so multipolygons in the simplified land cover and water (`osm_landcovers_gen*`, `osm_waterareas_gen*`) can't be compared like that. They have to be the same ones, apart from any right at the size limit in `mapping.yaml`, with the same total area within 0.01%. That tolerance is for all of them together. Polygons from single ways have to be identical.

To check that these have nothing to do with the change, Germany's multipolygons were imported 13 times with the *upstream* mapping ([output](results/germany-repeat/germany.txt)). In 2 of 12 comparisons with the first import, the point of [one multipolygon](https://www.openstreetmap.org/relation/20433244) had moved by 11 m. The first import also lacked [another multipolygon](https://www.openstreetmap.org/relation/12743696) in `osm_landcovers_gen0` that the 12 others had, because its simplified area was 497,733 m² instead of 503,091 m² and the limit is 500,000 m².

Row order also varies between imports, overlapping features draw in row order, and PostgreSQL returns groups in another order when it picks another plan. Tiles are therefore compared under controlled ordering: both renderers read one database, with only the route tables swapped and copied in a fixed order, and with hash aggregation, parallel workers and synchronized scans turned off ([share.sh](scripts/share.sh), [serve.sh](scripts/serve.sh)).

The renderer's own tests, `clippy` and `fmt` give the same results on both commits ([output](results/rust.txt)).

### Repeated values

The importer keeps a repeated value, so `route=foot;bicycle;foot` gives two identical `foot` rows in `osm_routes`. The planet had none on 22 December 2026 ([counts](results/counts.txt)). As a test, *every* row of `osm_routes` was doubled. All members kept their colours, offsets and labels, and all sampled tiles and map exports with a legend stayed the same. The queries remove duplicates with `uniq`, `GROUP BY`, `DISTINCT ON` or `LIMIT 1`.

In Germany, doubling the rows changed which *geometry* PostgreSQL selected for two member ids at z11. Each of them is both a node and a way in some route, like 15 other ids there. The queries group by the bare id and take the first geometry in the group, so the result depends on the order in which rows are read. Storing the original rows in reverse order, without duplicates, changes that choice for 16 of the 17 ids at z12 and above. The comparison only lets such a difference through if both sides have the same geometries to choose from ([render.py](scripts/render.py), `members`).

### Diff updates

On the made-up relations, a diff that adds, edits and removes lists gives the same tables as a new import of the edited data, and so does a second diff that touches every relation. Coordinates are compared to 10 cm there, because the importer's cache rounds them by about 1 mm and a diff doesn't.

`route_members` is matched by `type`, because a match for each route in the list makes the importer simplify a relation's members once per match. After one diff, a member then had 4 rows in `osm_route_members`, 16 in `_gen1` and 64 in `_gen0`. With the patch it has one in each.

### Existing databases

New and edited relations with lists appear as soon as `imposm run` uses the new mapping. A re-import adds the existing ones.

As an experiment, one change file with only those relations also gave the same tables as a new import (to 10 cm), in 0.5 s for Durham and 1.7 s for Denmark. It was only tested with the same extract that the database was made from, not on a database that `imposm run` had kept up to date:

```sh
osmium tags-filter -R extract.osm.pbf r/type=route -o routes.osm.pbf
osmium tags-filter -R routes.osm.pbf 'r/route=*;*' 'r/network=*;*' -o lists.osc.gz
cp last.state.txt last.state.txt.saved      # in the diff directory, with `imposm run` stopped
imposm diff <the usual options> lists.osc.gz
mv last.state.txt.saved last.state.txt
```

A change file without a state resets `last.state.txt`, and replication would then lose its place.

### Cost

Each pair ran on one GitHub runner (4 Arm cores, 16 GB), alternating between the two mappings. Medians, upstream → patch, with a pair for each job where there were two:

| | Slovakia | Denmark | County Durham | Germany |
| --- | ---: | ---: | ---: | ---: |
| Relations with lists | 0 | 4 | 17 | 34 |
| Import | 176.9 → 178.9 s, 182.6 → 181.7 s | 242.1 → 241.0 s | 13.3 → 13.2 s | 5,457 → 5,527 s, 5,461 → 5,496 s |
| Database | 2.64 → 2.64 GB | 3.43 → 3.43 GB | 0.20 → 0.20 GB | 37.09 → 37.09 GB |
| Tiles with such a trail, z9–z16 | | −1.3% to +8.5% | −1.3% to +19.5% | |
| Tiles without one, z9–z16 | −1.7% to +1.6% | 0.0% to +0.8% | −0.7% to +0.6% | |

For tiles, one database holds both sets of route tables, and PostgreSQL chooses its own plans. "With such a trail" is the tile with the most vertices of relations with lists, "without" the tile where the most route members start, away from those relations. The largest increase in a median was 9 ms. Germany's tile times aren't reported, because memory ran short earlier in those jobs. Tiles were also timed from the two complete databases, where a plan for another table can differ by chance as well.

A tile with such a trail has more to draw. Against *separate relations* for the same trail, it takes between 1.0% less and 1.4% more in Denmark, and between 0.6% less and 1.2% more in Durham. That comparison uses the controlled ordering described above, with its restrictions on plans.

**Query plans.** On both sides, the queries find roads and route members through the indexes on their geometry and ids. The one exception is the same on both sides: a z12 tile covers half of Durham's 5,000 route members, and PostgreSQL reads that table whole. Otherwise a plan isn't always the same: PostgreSQL may read the small `osm_routes` table whole or by an index, combine or swap indexes, scan one directly or through a bitmap, or group rows another way. It decides from estimates, which change with the number of routes and with the random sample that `ANALYZE` takes. Each query was therefore planned after 20 runs of `ANALYZE` on each side:

- **Slovakia** (the same routes on both sides): 12 of 15 queries always had one plan in both jobs, the same on both sides. The others switched between plans by chance.
- **Denmark:** 20 of 28 always had the same plan. The other 8 had two or three plans each. In three of them, the most common plan wasn't the same on both sides.
- **Durham** (141 routes, 182 with the patch): 17 of 24 always had the same plan. The other 7 always had another plan with the patch.
- **Germany:** 13 of 29 always had the same plan in one job and 12 of 29 in the other. Of the rest, nearly all switched between two to four plans on both sides. The z14 query for roads in the tile without such a trail always had another plan with the patch in one job, because PostgreSQL read `osm_landcovers`, which isn't part of the change, by another index. In the other job, both sides nearly always had the same plan.

The plans are in the `-plans.txt` and `-shapes.txt` files in [results](results).

**Swapping.** `dataset.sh` prints how many pages were swapped. There were none in the runs for Slovakia, Denmark and Durham, or in the jobs that Germany's import times are from.

### Germany

Germany's results come from several jobs that ran with earlier versions of the scripts:

| Results | Contents | Scripts at |
| --- | --- | --- |
| [germany-1](results/germany-1/germany.txt), [germany-2](results/germany-2/germany.txt) | Tables, plans and tiles | `b0683cb` |
| [germany-members](results/germany-members/germany.txt) | Every route member, from the route relations alone | `9f017ca` |
| [germany-imports-1](results/germany-imports-1/germany.txt), [germany-imports-2](results/germany-imports-2/germany.txt) | Import times and tables | `df31673` |
| [germany-repeat](results/germany-repeat/germany.txt) | What varies between imports with the same mapping | current |

- **Don't use the times in `germany-1` and `germany-2`.** Both swapped during the imports. The import times above are from the two `germany-imports` jobs, with swap turned off and `maintenance_work_mem` at 256 MB instead of 1 GB so that memory was enough.
- **The tables were compared less strictly.** The simplified land cover and water passed if they had the same number of rows and the same total area within 0.01%.
- **Some rows that differ aren't identified.** `osm_pois` differs in `germany-1` and `germany-imports-1`, and `osm_landcovers_gen0` has one row fewer in the latter. Those runs recorded table hashes and row counts without the ids. Repeating the upstream import reproduced both kinds of difference, but can't show that the same objects were behind them.
- **Three jobs were marked as failed**, for these tables and for two shortcomings of the earlier scripts:
  - `germany-1` and `germany-2` list three relations that weren't imported although the extract has all their ways. With `-limitto`, the importer also skips a relation if the extract lacks its *first* node or way. The other jobs know that rule.
  - `germany-1` reports a geometry that changed when rows were doubled or reversed. That check included members that are relations. The importer gives those an empty geometry, which the renderer's queries never match. `germany-members` leaves them out.

The `germany` jobs in [the workflow](.github/workflows/evidence.yml) would do all of this with the current scripts and without swap. They haven't been run to the end.

### Pictures

From unmodified extracts. Upstream is on the left, the patch on the right.

| | |
| --- | --- |
| **[Kystsporet](https://www.openstreetmap.org/relation/14614645)**, Denmark: `bicycle;hiking`, `rcn;rwn` | |
| ![](images/kystsporet-z14-upstream.png) | ![](images/kystsporet-z14-patch.png) |
| **[Maratonringen](https://www.openstreetmap.org/relation/3278018)** and its red sister route, Denmark: `bicycle;hiking`, `lcn` | |
| ![](images/maratonringen-z14-upstream.png) | ![](images/maratonringen-z14-patch.png) |
| **[Waskerley Way](https://www.openstreetmap.org/relation/9395252)**, England: `bicycle;hiking;horse`, `lcn;lwn;lhn` | |
| ![](images/waskerley-z13-upstream.png) | ![](images/waskerley-z13-patch.png) |
| **[Kelloe Way](https://www.openstreetmap.org/relation/10059029)** and other railway paths, England: `foot;bicycle;horse`, `lwn;lcn;lhn` | |
| ![](images/kelloe-z14-upstream.png) | ![](images/kelloe-z14-patch.png) |
| **High Tatras**, Slovakia: no relations with lists, so the pictures are identical | |
| ![](images/slovakia-z13-upstream.png) | ![](images/slovakia-z13-patch.png) |

### Not tested

- An import of the whole of Europe.
- Tile times for Germany.
- The live server's load, cache and hardware.
- Shading and contours, which don't use the route tables.

## Reproduce

You need Linux with Docker, `sudo` rights (each import starts with empty file caches), Python 3.12 with `psycopg2` and `pillow`, and `curl`. Durham takes about 1 GB of disk. Germany takes nearly 100 GB and several hours.

```sh
source versions.sh
git clone "$IMPOSM" imposm && git -C imposm checkout "$IMPOSM_COMMIT"
git clone "$FORK" repo && git -C repo checkout "$PATCH"
docker build -t freemap-db -f docker/Dockerfile.db imposm
docker build -t freemap-renderer -f docker/Dockerfile.renderer repo
scripts/up.sh                               # checks out both commits and starts PostGIS

scripts/fixture.sh                          # the rules, on made-up relations

curl -Lo data/durham.osm.pbf https://download.geofabrik.de/europe/united-kingdom/england/durham-261221.osm.pbf
scripts/dataset.sh durham 5 base 60 30 split old
```

[The workflow](.github/workflows/evidence.yml) runs the same scripts on GitHub's `ubuntu-24.04-arm` runners (4 cores, 16 GB).

| Script | What it does |
| --- | --- |
| [import.sh](scripts/import.sh) | "Importing OSM data" from the project's README, step by step |
| [fixture.sh](scripts/fixture.sh) | Checks 26 kinds of list and 45 single values against separate relations, then diff updates and existing databases |
| [count.py](scripts/count.py) | Counts the relations with lists in OpenStreetMap |
| [compare.py](scripts/compare.py) | Compares every table of two databases, and checks every route relation of an extract against its tags |
| [dataset.sh](scripts/dataset.sh) | Runs everything for one extract |
| [repeat.sh](scripts/repeat.sh) | Imports the multipolygons of an extract several times with the same mapping, to see what varies |
| [render.py](scripts/render.py) | Compares tiles and exports byte for byte, saves query plans, and takes the timings |

The renderer runs without shading, contours, coastlines and country borders, which don't come from the OSM import, so the sea is white. [stubs.sql](scripts/stubs.sql) stands in for the last two.

## Data

The images and results contain information from OpenStreetMap, © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under the [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/). The extracts are from [Geofabrik](https://download.geofabrik.de/), dated 2026-12-21. The map style and renderer are [Freemap's](https://github.com/FreemapSlovakia/freemap-outdoor-map).
