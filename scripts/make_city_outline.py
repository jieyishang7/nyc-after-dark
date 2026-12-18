"""NYC boundary for the map: public/data/nyc_outline.geojson.

Dissolves the 2020 census tracts in public/data/nyc_tracts.geojson into one
shape (gaps under ~800 m, such as parks and airports without
tracts, closed with a ~400 m buffer), drops pieces under
~0.05 sq km and simplifies by ~20 m. Writes two features:
  kind=outline  the boundary as lines (faint white line on the map)
  kind=mask     a large rectangle with NYC cut out (darkens everything else)
Needs shapely:  pip install shapely
"""
import json
from pathlib import Path

from shapely.geometry import MultiLineString, Polygon, box, mapping, shape
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "public/data/nyc_tracts.geojson"
OUT = ROOT / "public/data/nyc_outline.geojson"

geoms = [shape(f["geometry"]).buffer(0) for f in json.loads(SRC.read_text())["features"]]
city = unary_union(geoms).buffer(0.004).buffer(-0.004)
parts = [p for p in (city.geoms if city.geom_type == "MultiPolygon" else [city]) if p.area > 5e-6]
rings = [p.exterior.simplify(0.0002) for p in parts]

outline = MultiLineString([list(r.coords) for r in rings])
mask = Polygon(box(-76.5, 39.5, -71.5, 42.0).exterior.coords, [list(r.coords) for r in rings])

OUT.write_text(json.dumps({"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {"kind": "mask"}, "geometry": mapping(mask)},
    {"type": "Feature", "properties": {"kind": "outline"}, "geometry": mapping(outline)},
]}, separators=(",", ":")))
print(f"{len(parts)} pieces -> {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KB)")
