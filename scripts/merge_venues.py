"""Combine OpenStreetMap bars and NYSLA licensed premises into one display layer.

Inputs:
  public/data/osm_bars.geojson                   (scripts/prepare_osm_bars.py)
  public/data/NYC_bar_candidates_subway.geojson  (scripts/compute_subway_distance.py)
Output:
  public/data/venues_merged.geojson

Rule (display only; the hexagon hot spot analysis still uses all 3,024
licensed premises):
  * Every OSM venue is kept, because it carries a venue type and sometimes
    opening hours. If a licensed premises record lies within MATCH_M metres,
    the OSM venue is marked as also appearing in the NYSLA data.
  * A licensed premises record is dropped as a likely duplicate when an OSM
    venue lies within MATCH_M metres; otherwise it is kept as
    "Licensed premises (type unknown)".
Names cannot be matched (NYSLA lists legal entities, OSM lists trading names),
so this is a distance rule. In dense blocks a neighbouring venue may be
treated as a duplicate; in sparse areas a duplicate more than MATCH_M apart
(e.g. different geocoding) survives.

Run from the project folder:  python3 scripts/merge_venues.py [match_m]
"""

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MATCH_M = float(sys.argv[1]) if len(sys.argv) > 1 else 30.0

osm = json.loads((ROOT / "public/data/osm_bars.geojson").read_text())["features"]
lic = json.loads((ROOT / "public/data/NYC_bar_candidates_subway.geojson").read_text())["features"]

KX = 6_371_008.8 * math.cos(math.radians(40.7)) * math.pi / 180
KY = 6_371_008.8 * math.pi / 180


def xy(f):
    lon, lat = f["geometry"]["coordinates"][:2]
    return lon * KX, lat * KY


def bucket(x, y):
    return int(x // MATCH_M), int(y // MATCH_M)


grid = defaultdict(list)
for i, f in enumerate(osm):
    grid[bucket(*xy(f))].append(i)


def osm_within(f):
    x, y = xy(f)
    bx, by = bucket(x, y)
    found = []
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for i in grid.get((bx + dx, by + dy), []):
                ox, oy = xy(osm[i])
                if math.hypot(ox - x, oy - y) <= MATCH_M:
                    found.append(i)
    return found


osm_matched = set()
kept_lic, dropped_lic = [], 0
for f in lic:
    hits = osm_within(f)
    if hits:
        dropped_lic += 1
        osm_matched.update(hits)
    else:
        kept_lic.append(f)

features = []
for i, f in enumerate(osm):
    p = f["properties"]
    features.append({
        "type": "Feature",
        "geometry": f["geometry"],
        "properties": {
            "name": p["name"],
            "kind": p["type"],
            # Map colour group. OSM bars, beer gardens and type-unknown licensed
            # premises share one colour; the popup keeps the exact kind and source.
            "group": ("Bar / licensed venue" if p["type"] in ("Bar", "Beer garden")
                      else "Nightclub / karaoke" if p["type"] in ("Nightclub", "Karaoke")
                      else p["type"]),
            "address": None if p["address"] == "Not listed in OSM" else p["address"],
            "hours": p["opening_hours"],
            "source": "OpenStreetMap" + (" + NYSLA license nearby" if i in osm_matched else ""),
            "nearest_station": p["nearest_station"],
            "nearest_routes": p["nearest_routes"],
            "nearest_entrance_m": p["nearest_entrance_m"],
            "nearest_entrance_ft": round(p["nearest_entrance_m"] * 3.28084),
        },
    })
for f in kept_lic:
    p = f["properties"]
    features.append({
        "type": "Feature",
        "geometry": f["geometry"],
        "properties": {
            "name": p["legalname"],
            "kind": "Licensed premises (type unknown)",
            "group": "Bar / licensed venue",
            "address": p["actualaddressofpremises"],
            "hours": "Not available",
            "source": "NYSLA active license",
            "nearest_station": p["nearest_station"],
            "nearest_routes": p["nearest_routes"],
            "nearest_entrance_m": p["nearest_entrance_m"],
            "nearest_entrance_ft": round(p["nearest_entrance_m"] * 3.28084),
        },
    })

(ROOT / "public/data/venues_merged.geojson").write_text(
    json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":"))
)
print(f"Match distance {MATCH_M:.0f} m: OSM venues {len(osm)} "
      f"({len(osm_matched)} with a license nearby); licensed premises {len(lic)}, "
      f"dropped as likely duplicates {dropped_lic}, kept {len(kept_lic)}; "
      f"merged total {len(features)}")
