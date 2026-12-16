"""Add straight-line distance to the nearest subway entrance to each NYC venue.

Input:
  public/data/NYC_bar_candidates.geojson   (NYS Liquor Authority records)
  public/data/nyc_subway_entrances.geojson (MTA Subway Entrances and Exits: 2024,
                                            filtered to entry_allowed = YES)
Output:
  public/data/NYC_bar_candidates_subway.geojson

Method: great-circle (haversine) distance from each venue point to every
entrance point; the smallest value is kept. This is straight-line distance,
not walking distance along streets.

Run from the project folder:  python3 scripts/compute_subway_distance.py
"""

import json
import math
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "public" / "data"
EARTH_RADIUS_M = 6_371_008.8


def haversine_m(lon1, lat1, lon2, lat2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


def band(meters):
    if meters <= 400:
        return "0-400 m"
    if meters <= 800:
        return "400-800 m"
    return "over 800 m"


venues = json.loads((DATA / "NYC_bar_candidates.geojson").read_text())
entrances = json.loads((DATA / "nyc_subway_entrances.geojson").read_text())

stations = [
    (
        f["geometry"]["coordinates"][0],
        f["geometry"]["coordinates"][1],
        f["properties"].get("stop_name", ""),
        f["properties"].get("daytime_routes", ""),
    )
    for f in entrances["features"]
    if f.get("geometry")
]

for feature in venues["features"]:
    lon, lat = feature["geometry"]["coordinates"][:2]
    best = min(stations, key=lambda s: haversine_m(lon, lat, s[0], s[1]))
    dist = haversine_m(lon, lat, best[0], best[1])
    props = feature["properties"]
    props["nearest_entrance_m"] = round(dist)
    props["nearest_station"] = best[2]
    props["nearest_routes"] = best[3]
    props["subway_band"] = band(dist)

out = DATA / "NYC_bar_candidates_subway.geojson"
out.write_text(json.dumps(venues))
print(f"Wrote {len(venues['features'])} venues to {out.name}")
