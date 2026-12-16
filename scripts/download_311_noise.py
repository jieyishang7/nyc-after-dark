"""Download nighttime 311 noise complaints related to nightlife (Jan 1 - Sep 30, 2026).

Source: 311 Service Requests from 2020 to Present, NYC Open Data (erm2-nwe9).
Filters:
  - created_date from 2026-01-01 up to 2026-10-01
  - created hour 22:00-04:59
  - complaint_type "Noise - Commercial" or "Noise - Street/Sidewalk"
    (residential, vehicle, construction etc. are left out)
  - records with coordinates inside NYC's bounding box
Output:
  data/raw/noise_night_2026.geojson

Run from the project folder:  python3 scripts/download_311_noise.py
"""

import json
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "raw" / "noise_night_2026.geojson"
URL = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"
where = (
    "created_date >= '2026-01-01' AND created_date < '2026-10-01' "
    "AND (date_extract_hh(created_date) >= 22 OR date_extract_hh(created_date) < 5) "
    "AND complaint_type in('Noise - Commercial','Noise - Street/Sidewalk')"
)
rows, offset, page = [], 0, 50000
while True:
    q = urllib.parse.urlencode({
        "$select": "unique_key,created_date,complaint_type,descriptor,latitude,longitude",
        "$where": where, "$order": "unique_key", "$limit": page, "$offset": offset})
    with urllib.request.urlopen(f"{URL}?{q}", timeout=300) as resp:
        batch = json.load(resp)
    rows.extend(batch)
    if len(batch) < page:
        break
    offset += page

features, dropped = [], 0
for r in rows:
    try:
        lat, lon = float(r.get("latitude", 0)), float(r.get("longitude", 0))
    except (TypeError, ValueError):
        lat = lon = 0.0
    if not (40.4 < lat < 41.0 and -74.3 < lon < -73.6):
        dropped += 1
        continue
    features.append({
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": {
            "type": "commercial" if r["complaint_type"] == "Noise - Commercial" else "street",
            "descriptor": r.get("descriptor"),
            "created": r.get("created_date"),
        },
    })
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps({"type": "FeatureCollection", "features": features}))
print(f"Downloaded {len(rows)}; kept {len(features)}; dropped {dropped} without coordinates")
