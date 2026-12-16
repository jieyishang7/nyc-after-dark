"""A basemap made only from NYC Open Data (no OpenStreetMap tiles).

Inputs (data/raw/, all NYC Open Data):
  nyc_borough_boundaries.geojson   Borough Boundaries, water excluded (gthc-hcne)
  nyc_centerline.geojson           Centerline / CSCL, rw_type 1-3: streets,
                                   highways, bridges (inkn-q76z)
  nyc_parks.geojson                Parks Properties (enfh-gkve)
  nyc_census_tracts_2020.geojson   2020 Census Tracts (63ge-mke6), used only for
                                   neighbourhood (NTA) label positions
Outputs:
  public/data/basemap/land.geojson        simplified borough land
  public/data/basemap/parks.geojson       simplified parks (name kept for big parks)
  public/data/basemap/streets.geojson     all streets in one MultiLineString (no names)
  public/data/basemap/major.geojson       avenues/boulevards (width >= 60 ft),
                                          highways and bridges, merged by name
  public/data/basemap/labels.geojson      neighbourhood and borough label points
  public/style-nyc.json                   MapLibre style using the files above

Label fonts come from MapLibre's demo glyph server (demotiles.maplibre.org).
Colours: MapLibre navy (#111827) and periwinkle (#8BB4F7). Change COLORS and
run again:  python3 scripts/make_nyc_basemap.py
"""

import json
import math
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data/raw"
OUT = ROOT / "public/data/basemap"
BASE = "/nyc-after-dark"   # site base path (astro.config.mjs)
GLYPHS = "https://demotiles.maplibre.org/font/{fontstack}/{range}.pbf"
FONT_BOLD = ["Open Sans Semibold"]
FONT = ["Noto Sans Regular"]

COLORS = {
    "water": "#0a0f1c",
    "land": "#111827",
    "park": "#132a2a",
    "street": "#24314f",
    "major": "#2b3a5e",
    "highway": "#3d5285",
    "outline": "#2b3a5e",
    "label": "#7f95c2",
    "label_strong": "#8bb4f7",
    "street_label": "#5f739e",
    "halo": "#0a0f1c",
}

KX = 6_371_008.8 * math.cos(math.radians(40.7)) * math.pi / 180
KY = 6_371_008.8 * math.pi / 180


def simplify(ring, tol, closed=True):
    """Douglas-Peucker in metres. Closed rings are split at the farthest vertex."""
    pts = [(c[0] * KX, c[1] * KY) for c in ring]
    last = len(pts) - 1
    if last < 2:
        return [[round(c[0], 5), round(c[1], 5)] for c in ring]
    if closed:
        if last < 4:
            return [[round(c[0], 5), round(c[1], 5)] for c in ring]
        far = max(range(1, last), key=lambda k: math.dist(pts[0], pts[k]))
        keep, stack = {0, far, last}, [(0, far), (far, last)]
    else:
        keep, stack = {0, last}, [(0, last)]
    while stack:
        i, j = stack.pop()
        (ax, ay), (bx, by) = pts[i], pts[j]
        dx, dy = bx - ax, by - ay
        L = math.hypot(dx, dy) or 1e-9
        best, idx = 0.0, None
        for k in range(i + 1, j):
            d = abs(dy * (pts[k][0] - ax) - dx * (pts[k][1] - ay)) / L
            if d > best:
                best, idx = d, k
        if idx is not None and best > tol:
            keep.add(idx)
            stack += [(i, idx), (idx, j)]
    out = [[round(ring[k][0], 5), round(ring[k][1], 5)] for k in sorted(keep)]
    if closed and len(out) < 4:
        return None
    return out


def polys(geom, tol):
    coords = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    out = []
    for poly in coords:
        rings = [r for r in (simplify(ring, tol) for ring in poly) if r]
        if rings:
            out.append(rings)
    return out


def write(name, features):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(json.dumps({"type": "FeatureCollection", "features": features},
                                       separators=(",", ":")))
    return (OUT / name).stat().st_size // 1024


def load(name):
    return json.loads((RAW / name).read_text())["features"]


# ------------------------------------------------------------------ land, parks
land = [{"type": "Feature", "properties": {"borough": f["properties"]["boroname"]},
         "geometry": {"type": "MultiPolygon", "coordinates": polys(f["geometry"], 8)}}
        for f in load("nyc_borough_boundaries.geojson")]

parks = []
for f in load("nyc_parks.geojson"):
    if not f.get("geometry"):
        continue
    acres = float(f["properties"].get("acres") or 0)
    p = polys(f["geometry"], 5)
    if p:
        parks.append({"type": "Feature",
                      "properties": {"name": f["properties"].get("signname") if acres >= 40 else None},
                      "geometry": {"type": "MultiPolygon", "coordinates": p}})

# ------------------------------------------------------------------ streets
minor_lines, major = [], defaultdict(list)
for f in load("nyc_centerline.geojson"):
    g, p = f.get("geometry"), f["properties"]
    if not g:
        continue
    lines = g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]
    rw = p.get("rw_type")
    width = float(p.get("streetwidth") or 0)
    kind = "highway" if rw in ("2", "3") else ("major" if width >= 60 else None)
    for line in lines:
        s = simplify(line, 3, closed=False)
        if len(s) < 2:
            continue
        if kind:
            major[(kind, p.get("stname_label") or "")].append(s)
        else:
            minor_lines.append(s)

streets = [{"type": "Feature", "properties": {},
            "geometry": {"type": "MultiLineString", "coordinates": minor_lines}}]
majors = [{"type": "Feature", "properties": {"kind": k, "name": n.title() if n else None},
           "geometry": {"type": "MultiLineString", "coordinates": ls}}
          for (k, n), ls in major.items()]

# ------------------------------------------------------------------ labels
# Neighbourhood label = area-weighted centre of that NTA's census tracts.
acc = defaultdict(lambda: [0.0, 0.0, 0.0])
for f in load("nyc_census_tracts_2020.geojson"):
    nta = f["properties"]["ntaname"]
    for poly in f["geometry"]["coordinates"]:
        ring = poly[0]
        a = cx = cy = 0.0
        for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
            cr = x1 * y2 - x2 * y1
            a += cr
            cx += (x1 + x2) * cr
            cy += (y1 + y2) * cr
        if abs(a) < 1e-12:
            continue
        a /= 2
        acc[nta][0] += abs(a)
        acc[nta][1] += cx / (6 * a) * abs(a)
        acc[nta][2] += cy / (6 * a) * abs(a)
labels = [{"type": "Feature", "properties": {"name": n, "kind": "neighbourhood"},
           "geometry": {"type": "Point", "coordinates": [round(v[1] / v[0], 5), round(v[2] / v[0], 5)]}}
          for n, v in acc.items() if v[0] > 0 and "park-cemetery" not in n.lower()]
for name, lon, lat in [("MANHATTAN", -73.968, 40.79), ("BROOKLYN", -73.95, 40.645),
                       ("QUEENS", -73.82, 40.705), ("THE BRONX", -73.87, 40.845),
                       ("STATEN ISLAND", -74.15, 40.58)]:
    labels.append({"type": "Feature", "properties": {"name": name, "kind": "borough"},
                   "geometry": {"type": "Point", "coordinates": [lon, lat]}})

sizes = {n: write(n, fs) for n, fs in [("land.geojson", land), ("parks.geojson", parks),
                                       ("streets.geojson", streets), ("major.geojson", majors),
                                       ("labels.geojson", labels)]}

# ------------------------------------------------------------------ style
src = lambda f: {"type": "geojson", "data": f"{BASE}/data/basemap/{f}",
                 "attribution": "Basemap: NYC Open Data"}
C = COLORS
style = {
    "version": 8,
    "name": "NYC Open Data basemap (navy)",
    "glyphs": GLYPHS,
    "sources": {"land": src("land.geojson"), "parks": src("parks.geojson"),
                "streets": src("streets.geojson"), "major": src("major.geojson"),
                "labels": src("labels.geojson")},
    "layers": [
        {"id": "background", "type": "background", "paint": {"background-color": C["water"]}},
        {"id": "land", "type": "fill", "source": "land", "paint": {"fill-color": C["land"]}},
        {"id": "parks", "type": "fill", "source": "parks", "paint": {"fill-color": C["park"]}},
        {"id": "streets", "type": "line", "source": "streets", "minzoom": 12,
         "paint": {"line-color": C["street"],
                   "line-width": ["interpolate", ["linear"], ["zoom"], 12, 0.3, 16, 2.5]}},
        {"id": "major", "type": "line", "source": "major", "filter": ["==", ["get", "kind"], "major"],
         "paint": {"line-color": C["major"],
                   "line-width": ["interpolate", ["linear"], ["zoom"], 10, 0.4, 16, 4]}},
        {"id": "highway", "type": "line", "source": "major", "filter": ["==", ["get", "kind"], "highway"],
         "paint": {"line-color": C["highway"],
                   "line-width": ["interpolate", ["linear"], ["zoom"], 9, 0.5, 16, 5]}},
        {"id": "borough-outline", "type": "line", "source": "land",
         "paint": {"line-color": C["outline"], "line-width": 0.8}},
        {"id": "street-names", "type": "symbol", "source": "major", "minzoom": 14,
         "layout": {"text-field": ["get", "name"], "text-font": FONT, "text-size": 11,
                    "symbol-placement": "line"},
         "paint": {"text-color": C["street_label"], "text-halo-color": C["halo"], "text-halo-width": 1.2}},
        {"id": "park-names", "type": "symbol", "source": "parks", "minzoom": 12.5,
         "filter": ["has", "name"],
         "layout": {"text-field": ["get", "name"], "text-font": FONT, "text-size": 11},
         "paint": {"text-color": "#5f8f7f", "text-halo-color": C["halo"], "text-halo-width": 1.2}},
        {"id": "neighbourhoods", "type": "symbol", "source": "labels", "minzoom": 11.5, "maxzoom": 16,
         "filter": ["==", ["get", "kind"], "neighbourhood"],
         "layout": {"text-field": ["get", "name"], "text-font": FONT_BOLD,
                    "text-size": ["interpolate", ["linear"], ["zoom"], 11.5, 10, 15, 14],
                    "text-max-width": 8},
         "paint": {"text-color": C["label"], "text-halo-color": C["halo"], "text-halo-width": 1.5}},
        {"id": "boroughs", "type": "symbol", "source": "labels", "maxzoom": 12,
         "filter": ["==", ["get", "kind"], "borough"],
         "layout": {"text-field": ["get", "name"], "text-font": FONT_BOLD, "text-size": 13,
                    "text-letter-spacing": 0.2},
         "paint": {"text-color": C["label_strong"], "text-halo-color": C["halo"], "text-halo-width": 1.5}},
    ],
}
(ROOT / "public/style-nyc.json").write_text(json.dumps(style, indent=1))
old = ROOT / "public/data/nyc_land.geojson"
if old.exists():
    old.unlink()  # replaced by public/data/basemap/land.geojson
print("Wrote public/style-nyc.json; sizes (KB):", sizes,
      f"| parks {len(parks)}, minor street lines {len(minor_lines)}, major/highway names {len(majors)}, labels {len(labels)}")
