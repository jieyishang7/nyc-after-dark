"""Subway lines split into short pieces, each scored by nearby night reports.

Inputs:
  data/raw/gtfs_subway.zip         MTA static GTFS (rrgtfsfeeds.s3.amazonaws.com/gtfs_subway.zip)
  data/raw/nypd_night_2026.geojson night complaints, Jan-Sep 2026 (scripts/download_nypd_night.py)
  public/data/venues_merged.geojson (scripts/merge_venues.py)
Output:
  public/data/subway_segments.geojson

Method
  * For each route, the longest GTFS shape is taken as that route's line.
  * Each line is cut into pieces of about PIECE_M metres.
  * For every piece we count night reports whose NYPD premises type is
    STREET or TRANSIT - NYC SUBWAY and that lie within BUFFER_M metres of the
    piece, and express it per km and per mile of line. Bars/licensed premises within
    BUFFER_M are counted too (for the popup).
  * Several routes share the same track, so pieces can overlap on the map;
    they get the same score because the score depends only on location.
Underground lines run beneath streets, so "near the line" means street-level
reports above or beside it, plus reports inside the subway system that NYPD
geocodes to that spot. Counts are not adjusted for ridership or foot traffic.

Run from the project folder:  python3 scripts/subway_segments.py
"""

import csv
import io
import json
import math
import zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PIECE_M = 250.0
BUFFER_M = 100.0
LAT0 = 40.7
KX = 6_371_008.8 * math.cos(math.radians(LAT0)) * math.pi / 180
KY = 6_371_008.8 * math.pi / 180


def xy(lon, lat):
    return lon * KX, lat * KY


def lonlat(x, y):
    return x / KX, y / KY


z = zipfile.ZipFile(ROOT / "data/raw/gtfs_subway.zip")
read = lambda name: list(csv.DictReader(io.TextIOWrapper(z.open(name), "utf-8-sig")))
routes = {r["route_id"]: r for r in read("routes.txt")}
shape_route = {}
for t in read("trips.txt"):
    shape_route.setdefault(t["shape_id"], t["route_id"])
shapes = defaultdict(list)
for s in read("shapes.txt"):
    shapes[s["shape_id"]].append((int(s["shape_pt_sequence"]), float(s["shape_pt_lon"]), float(s["shape_pt_lat"])))

# Longest shape per route.
best = {}
for sid, pts in shapes.items():
    rid = shape_route.get(sid)
    if rid is None:
        continue
    pts.sort()
    line = [xy(lon, lat) for _, lon, lat in pts]
    length = sum(math.dist(a, b) for a, b in zip(line, line[1:]))
    if rid not in best or length > best[rid][0]:
        best[rid] = (length, line)


def cut(line, step):
    """Split a polyline into pieces of about `step` metres."""
    pieces, cur, acc = [], [line[0]], 0.0
    for a, b in zip(line, line[1:]):
        seg = math.dist(a, b)
        while acc + seg >= step and seg > 0:
            t = (step - acc) / seg
            p = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
            cur.append(p)
            pieces.append(cur)
            cur, a, seg, acc = [p], p, seg * (1 - t), 0.0
        cur.append(b)
        acc += seg
    if len(cur) > 1:
        pieces.append(cur)
    return pieces


def point_seg_dist(p, a, b):
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    L = dx * dx + dy * dy
    t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def index(points):
    grid = defaultdict(list)
    for p in points:
        grid[(int(p[0] // BUFFER_M), int(p[1] // BUFFER_M))].append(p)
    return grid


def count_near(piece, grid):
    xs = [p[0] for p in piece]
    ys = [p[1] for p in piece]
    found = 0
    for gx in range(int(min(xs) // BUFFER_M) - 1, int(max(xs) // BUFFER_M) + 2):
        for gy in range(int(min(ys) // BUFFER_M) - 1, int(max(ys) // BUFFER_M) + 2):
            for p in grid.get((gx, gy), []):
                if min(point_seg_dist(p, a, b) for a, b in zip(piece, piece[1:])) <= BUFFER_M:
                    found += 1
    return found


crimes = [
    xy(*f["geometry"]["coordinates"][:2])
    for f in json.loads((ROOT / "data/raw/nypd_night_2026.geojson").read_text())["features"]
    if f["properties"].get("premises") in {"STREET", "TRANSIT - NYC SUBWAY"}
]
venues = [xy(*f["geometry"]["coordinates"][:2])
          for f in json.loads((ROOT / "public/data/venues_merged.geojson").read_text())["features"]]
crime_grid, venue_grid = index(crimes), index(venues)

features = []
for rid, (_, line) in sorted(best.items()):
    r = routes.get(rid, {})
    for piece in cut(line, PIECE_M):
        length_km = sum(math.dist(a, b) for a, b in zip(piece, piece[1:])) / 1000
        if length_km < 0.02:
            continue
        n = count_near(piece, crime_grid)
        features.append({
            "type": "Feature",
            "geometry": {"type": "LineString",
                         "coordinates": [[round(c, 6) for c in lonlat(*p)] for p in piece]},
            "properties": {
                "route": r.get("route_short_name", rid),
                "route_name": r.get("route_long_name", ""),
                "reports": n,
                "reports_per_km": round(n / length_km, 1),
                "reports_per_mile": round(n / (length_km / 1.609344), 1),
                "venues": count_near(piece, venue_grid),
            },
        })

(ROOT / "public/data/subway_segments.geojson").write_text(
    json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":"))
)
v = sorted(f["properties"]["reports_per_mile"] for f in features)
q = lambda x: v[min(len(v) - 1, int(len(v) * x))]
print(f"{len(best)} routes, {len(features)} pieces; reports/mile percentiles "
      f"10/25/50/75/90/99/max: {q(.1)}, {q(.25)}, {q(.5)}, {q(.75)}, {q(.9)}, {q(.99)}, {v[-1]}")
