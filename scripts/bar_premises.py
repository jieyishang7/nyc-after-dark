"""Night crime reports that NYPD recorded as happening in a bar or nightclub.

Input:  data/raw/nypd_night_2026.geojson  (scripts/download_nypd_night.py;
        Jan 1 - Sep 30 2026, 22:00-04:59, assault / theft / robbery)
        public/data/nyc_tracts.geojson    (scripts/tract_hotspots.py; the
        `in_bar` field counts these reports per census tract)
Output: data/raw/bar_premises_summary.json, printed summary

"In a bar" = NYPD premises type "BAR/NIGHT CLUB" (PREM_TYP_DESC). It is the
premises the officer recorded, not a match to our venue points.

    python3 scripts/bar_premises.py
"""

import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
pts = json.loads((ROOT / "data/raw/nypd_night_2026.geojson").read_text())["features"]
tracts = json.loads((ROOT / "public/data/nyc_tracts.geojson").read_text())["features"]

PREM = "BAR/NIGHT CLUB"
inbar = [f["properties"] for f in pts if f["properties"]["premises"] == PREM]
total = len(pts)

by_group = Counter(p["group"] for p in inbar)
all_group = Counter(f["properties"]["group"] for f in pts)
by_offense = Counter(p["offense"] for p in inbar)
by_borough = Counter(p["borough"] for p in inbar)
by_law = Counter(p["law_cat"] for p in inbar)

# Neighbourhoods (NTA): sum the per-tract counts.
nta = defaultdict(lambda: {"in_bar": 0, "crimes": 0, "licenses": 0, "borough": ""})
for t in tracts:
    p = t["properties"]
    n = nta[p["nta"]]
    n["in_bar"] += p["in_bar"]
    n["crimes"] += p["crimes"]
    n["licenses"] += p["licenses"]
    n["borough"] = p["borough"]
assert sum(n["in_bar"] for n in nta.values()) == len(inbar), "tract counts do not match"

top = sorted(nta.items(), key=lambda kv: -kv[1]["in_bar"])[:10]

summary = {
    "premises": PREM,
    "in_bar": len(inbar),
    "all_night_reports": total,
    "share_pct": round(100 * len(inbar) / total, 1),
    "by_group": dict(by_group.most_common()),
    "share_of_group_pct": {g: round(100 * by_group[g] / all_group[g], 1) for g in all_group},
    "by_offense": dict(by_offense.most_common()),
    "by_law_cat": dict(by_law.most_common()),
    "by_borough": dict(by_borough.most_common()),
    "top_neighbourhoods": [
        {"nta": k, "borough": v["borough"], "in_bar": v["in_bar"],
         "share_of_area_reports_pct": round(100 * v["in_bar"] / v["crimes"], 1) if v["crimes"] else None,
         "licenses": v["licenses"]}
        for k, v in top
    ],
}
(ROOT / "data/raw/bar_premises_summary.json").write_text(json.dumps(summary, indent=2))
print(json.dumps(summary, indent=2))
