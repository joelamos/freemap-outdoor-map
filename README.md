# Semicolon lists in route relations: tests and measurements

This branch compares two commits that differ only in `mapping.yaml`. They're pinned in [versions.sh](versions.sh), along with the commit of [Freemap's imposm3 fork](https://github.com/FreemapSlovakia/imposm3) that imports the data. Nothing here is meant to be merged.

Both databases exist side by side in every run, so tables, tiles and timings are compared directly.

## Results

The raw output of every run is in [results](results).

### Lists against separate relations

Each relation with lists was replaced by the equivalent separate relations, one for each kind of route, and imported with the upstream mapping. The renderer's own marking, label and legend queries then ran over every way at once, and tiles were compared byte for byte.

| Extract | Relations with lists | Ways compared | Different | Tile pairs | Different |
| --- | ---: | ---: | ---: | ---: | --- |
| Durham | 17 | 4,331 | 0 | 548 | z12 base map only |
| Denmark | 4 | 80,841 | 0 | 1,024 | z12 base map only |
| Germany | GER | GER | GER | GER | GER |

At z12 the base map draws a road once for each route relation it belongs to. That happens today with separate relations. A relation with lists is one relation, so its roads are drawn once. On the made-up relations that changes 3% of a tile's pixels, along the edges of the lines.

Single-value relations and 23 kinds of list, such as spaces, empty and unknown values, and any order, are checked on [made-up relations](results/fixture.txt). With the upstream mapping, 21 of those 63 cases fail.

### Everything else

| Extract | Ways outside those relations | Different | Tile pairs away from them | Different |
| --- | ---: | ---: | ---: | ---: |
| Slovakia (no relations with lists) | 100,228 | 0 | SLO | SLO |
| Durham | 3,994 | 0 | 304 | 0 |
| Denmark | 80,429 | 0 | 1,666 | 0 |
| Germany | GER | GER | GER | GER |

All other tables have the same rows. The importer doesn't always write the rings of a multipolygon in the same order, so two imports with the *same* mapping differ in that too, and in how simplified polygons come out. Those tables are compared with normalized geometries.

Because the row order also varies between imports, and overlapping features draw in row order, tiles are compared with only the route tables swapped.

### Repeated values

The importer keeps a repeated value, so `route=foot;bicycle;foot` gives two identical `foot` rows in `osm_routes`. No relation in the planet has one ([counts](results/counts.txt)), and nothing that reads the table can tell: with *every* row of `osm_routes` doubled, all ways, tiles and map exports with a legend stay the same. Each query removes duplicates with `uniq`, `GROUP BY`, `DISTINCT ON` or `LIMIT 1`.

### Existing databases

New and edited relations with lists work as soon as `imposm run` uses the new mapping. A re-import adds the existing ones. One change file does that too, which took 1.4 s for Denmark and gave the same tables as a new import:

```sh
osmium tags-filter -R extract.osm.pbf 'r/route=*;*' 'r/network=*;*' -o lists.osc.gz
imposm diff <the usual options> lists.osc.gz
```

Stop `imposm run` first and keep a copy of `last.state.txt`. A change file without a state resets it, and replication needs it back afterwards. The extract must not be older than the database, or it would bring back old versions of these relations.

### Cost

COST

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
- The live server's load, cache and hardware.
- Shading and contours, which don't use the route tables.

## Reproduce

You need Docker, Python 3 with `psycopg2` and `pillow`, and `curl`. Durham takes about 1 GB of disk. Germany takes nearly 100 GB and several hours.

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
| [fixture.sh](scripts/fixture.sh) | Checks 23 kinds of list and 40 single-value combinations against separate relations, then diff updates and existing databases |
| [compare.py](scripts/compare.py) | Compares every table of two databases, and checks every route relation of an extract against its tags |
| [dataset.sh](scripts/dataset.sh) | Runs everything for one extract |
| [render.py](scripts/render.py) | Compares tiles and exports byte for byte, saves query plans, and takes the timings |

The renderer runs without shading, contours, coastlines and country borders, which don't come from the OSM import, so the sea is white. [stubs.sql](scripts/stubs.sql) stands in for the last two.

## Data

The images and results contain information from OpenStreetMap, © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under the [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/). The extracts are from [Geofabrik](https://download.geofabrik.de/), dated 2026-12-21. The map style and renderer are [Freemap's](https://github.com/FreemapSlovakia/freemap-outdoor-map).
