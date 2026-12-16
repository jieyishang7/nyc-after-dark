"""Turn the OpenStreetMap bar/club query into a web layer.

Input:
  data/raw/osm_nyc_bars.json   Overpass API result (amenity = bar, pub,
                               nightclub, biergarten, karaoke_box; leisure =
                               karaoke) inside New York City (wikidata Q60).
                               The snapshot's OSM date is in its "osm3s"
                               header (timestamp_osm_base).
  public/data/nyc_subway_entrances.geojson
Output:
  public/data/osm_bars.geojson

Query used (Overpass QL):
  [out:json][timeout:120];
  area["wikidata"="Q60"]->.nyc;
  (nwr["amenity"~"^(bar|pub|nightclub|biergarten)$"](area.nyc);
   nwr["amenity"="karaoke_box"](area.nyc);
   nwr["leisure"="karaoke"](area.nyc););
  out center tags;

OSM is volunteer-mapped: coverage is incomplete and opening hours may be
missing or out of date. Data (c) OpenStreetMap contributors, ODbL.

Run from the project folder:  python3 scripts/prepare_osm_bars.py
"""

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
raw = json.loads((ROOT / "data/raw/osm_nyc_bars.json").read_text())
entrances = json.loads((ROOT / "public/data/nyc_subway_entrances.geojson").read_text())

stations = [
    (*f["geometry"]["coordinates"][:2], f["properties"].get("stop_name", ""),
     f["properties"].get("daytime_routes", ""))
    for f in entrances["features"] if f.get("geometry")
]


def haversine_m(lon1, lat1, lon2, lat2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * 6_371_008.8 * math.asin(math.sqrt(a))


TYPE = {"bar": "Bar", "pub": "Pub", "biergarten": "Beer garden",
        "nightclub": "Nightclub", "karaoke_box": "Karaoke"}

features = []
for e in raw["elements"]:
    tags = e.get("tags", {})
    lon = e.get("lon", e.get("center", {}).get("lon"))
    lat = e.get("lat", e.get("center", {}).get("lat"))
    if lon is None or lat is None:
        continue
    kind = TYPE.get(tags.get("amenity"), "Karaoke" if tags.get("leisure") == "karaoke" else "Bar")
    best = min(stations, key=lambda s: haversine_m(lon, lat, s[0], s[1]))
    address = " ".join(x for x in (tags.get("addr:housenumber"), tags.get("addr:street")) if x)
    features.append({
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
        "properties": {
            "osm_id": f"{e['type']}/{e['id']}",
            "name": tags.get("name") or "Unnamed",
            "type": kind,
            "address": address or "Not listed in OSM",
            "opening_hours": tags.get("opening_hours") or "Not listed in OSM",
            "has_hours": "opening_hours" in tags,
            "nearest_entrance_m": round(haversine_m(lon, lat, best[0], best[1])),
            "nearest_station": best[2],
            "nearest_routes": best[3],
        },
    })

(ROOT / "public/data/osm_bars.geojson").write_text(
    json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":"))
)
counts = {}
for f in features:
    counts[f["properties"]["type"]] = counts.get(f["properties"]["type"], 0) + 1
print(f"OSM snapshot: {raw.get('osm3s', {}).get('timestamp_osm_base')}")
print(f"Wrote {len(features)} venues; with opening_hours: "
      f"{sum(f['properties']['has_hours'] for f in features)}; by type: {counts}")
