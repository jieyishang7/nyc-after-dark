"""Download nighttime NYPD complaints (Jan 1 - Sep 30, 2026) for the atlas.

Source: NYPD Complaint Data Current (Year To Date), NYC Open Data (5uac-w243).
Filters:
  - occurrence date (cmplnt_fr_dt) from 2026-01-01 up to 2026-10-01
  - occurrence time (cmplnt_fr_tm) 22:00:00-04:59:59
  - five offense descriptions, grouped as assault / theft / robbery
  - records with usable coordinates only (latitude/longitude not 0 or empty)
Output:
  data/raw/nypd_night_2026.geojson  (not published with the site)

Run from the project folder:  python3 scripts/download_nypd_night.py
"""

import json
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "raw" / "nypd_night_2026.geojson"
URL = "https://data.cityofnewyork.us/resource/5uac-w243.json"

GROUPS = {
    "FELONY ASSAULT": "assault",
    "ASSAULT 3 & RELATED OFFENSES": "assault",
    "ROBBERY": "robbery",
    "PETIT LARCENY": "theft",
    "GRAND LARCENY": "theft",
}

offenses = ",".join(f"'{o}'" for o in GROUPS)
where = (
    "cmplnt_fr_dt >= '2026-01-01' AND cmplnt_fr_dt < '2026-10-01' "
    "AND (cmplnt_fr_tm >= '22:00:00' OR cmplnt_fr_tm < '05:00:00') "
    f"AND ofns_desc in({offenses})"
)
fields = (
    "cmplnt_num,cmplnt_fr_dt,cmplnt_fr_tm,ofns_desc,law_cat_cd,"
    "boro_nm,prem_typ_desc,latitude,longitude"
)

rows, offset, page = [], 0, 50000
while True:
    query = urllib.parse.urlencode(
        {"$select": fields, "$where": where, "$order": "cmplnt_num",
         "$limit": page, "$offset": offset}
    )
    with urllib.request.urlopen(f"{URL}?{query}", timeout=180) as resp:
        batch = json.load(resp)
    rows.extend(batch)
    if len(batch) < page:
        break
    offset += page

features, dropped = [], 0
for r in rows:
    try:
        lat, lon = float(r.get("latitude", 0)), float(r.get("longitude", 0))
    except ValueError:
        lat = lon = 0.0
    # NYC bounding box; anything outside (including 0,0) is treated as missing.
    if not (40.4 < lat < 41.0 and -74.3 < lon < -73.6):
        dropped += 1
        continue
    features.append({
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": {
            "id": r.get("cmplnt_num"),
            "date": (r.get("cmplnt_fr_dt") or "")[:10],
            "time": r.get("cmplnt_fr_tm"),
            "offense": r.get("ofns_desc"),
            "group": GROUPS[r["ofns_desc"]],
            "law_cat": r.get("law_cat_cd"),
            "borough": r.get("boro_nm"),
            "premises": r.get("prem_typ_desc"),
        },
    })

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps({"type": "FeatureCollection", "features": features}))
print(f"Downloaded {len(rows)} records; kept {len(features)}; "
      f"dropped {dropped} without usable coordinates -> {OUT.relative_to(ROOT)}")

# Slim copy for the web heatmap: coordinates rounded to 5 decimals (~1 m)
# and only the crime group, so the browser loads ~4 MB instead of ~11 MB.
WEB = ROOT / "public" / "data" / "nypd_night_points.geojson"
slim = [
    {"type": "Feature",
     "geometry": {"type": "Point", "coordinates": [round(f["geometry"]["coordinates"][0], 5),
                                                   round(f["geometry"]["coordinates"][1], 5)]},
     "properties": {"g": f["properties"]["group"]}}
    for f in features
]
WEB.write_text(json.dumps({"type": "FeatureCollection", "features": slim}, separators=(",", ":")))
print(f"Wrote web copy -> {WEB.relative_to(ROOT)}")
