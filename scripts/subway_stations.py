"""One point per subway station, from the MTA entrance data.

Input:  public/data/nyc_subway_entrances.geojson  (MTA Subway Entrances and
        Exits: 2024, entry allowed; one point per entrance)
Output: public/data/nyc_subway_stations.geojson   (one point per station complex)

Entrances are grouped by `complex_id`; the station point is the average of its
entrances' coordinates. Routes from all entrances are combined. Distances in
the venue popups still use the nearest *entrance* (where you actually go in).

Run from the project folder:  python3 scripts/subway_stations.py
"""

import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
entrances = json.loads((ROOT / "public/data/nyc_subway_entrances.geojson").read_text())["features"]

groups = defaultdict(list)
for f in entrances:
    if f.get("geometry"):
        groups[f["properties"]["complex_id"]].append(f)

ORDER = "1234567ACEBDFMGJZLNQRWS"


def route_key(r):
    return (ORDER.index(r[0]) if r and r[0] in ORDER else 99, r)


features = []
for cid, fs in groups.items():
    lon = sum(f["geometry"]["coordinates"][0] for f in fs) / len(fs)
    lat = sum(f["geometry"]["coordinates"][1] for f in fs) / len(fs)
    routes = sorted({r for f in fs for r in (f["properties"].get("daytime_routes") or "").split()}, key=route_key)
    names = defaultdict(int)
    for f in fs:
        names[f["properties"].get("stop_name") or ""] += 1
    features.append({
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
        "properties": {
            "complex_id": cid,
            "name": max(names, key=names.get),
            "routes": " ".join(routes),
            "entrances": len(fs),
        },
    })

(ROOT / "public/data/nyc_subway_stations.geojson").write_text(
    json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":")))
print(f"{len(entrances)} entrances -> {len(features)} stations")

# 1/4-mile (402 m) straight-line circles around each station point, for the
# "short walk to the subway" layer. 64-sided polygons in a local projection.
import math

RADIUS_M = 0.25 * 1609.344
KX = 6_371_008.8 * math.cos(math.radians(40.7)) * math.pi / 180
KY = 6_371_008.8 * math.pi / 180
rings = []
for f in features:
    lon, lat = f["geometry"]["coordinates"]
    ring = [[round(lon + RADIUS_M * math.cos(a) / KX, 6), round(lat + RADIUS_M * math.sin(a) / KY, 6)]
            for a in (2 * math.pi * k / 64 for k in range(64))]
    ring.append(ring[0])
    rings.append({"type": "Feature", "properties": {"name": f["properties"]["name"]},
                  "geometry": {"type": "Polygon", "coordinates": [ring]}})
(ROOT / "public/data/nyc_subway_quarter_mile.geojson").write_text(
    json.dumps({"type": "FeatureCollection", "features": rings}, separators=(",", ":")))
print(f"Wrote {len(rings)} quarter-mile circles")
