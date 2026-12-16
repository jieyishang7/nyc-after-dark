"""Hexagon grid, counts and Getis-Ord Gi* hot spots for NYC.

Inputs (all in this project):
  public/data/NYC_bar_candidates_subway.geojson  licensed premises (+ subway distance)
  data/raw/nypd_night_2026.geojson               night complaints, Jan-Sep 2026
  data/raw/nyc_borough_boundaries.geojson        NYC borough boundaries, water excluded
Output:
  public/data/nyc_hex.geojson                    one polygon per land hexagon
  data/raw/hex_summary.json                      numbers used in the text

Method
  * Grid: pointy-top hexagons, 500 m flat-to-flat (about 0.217 km2 each), laid
    out in a local planar projection centred on NYC (equirectangular at
    40.7 N; distortion is under 0.3% inside the city). A hexagon is kept when
    its centre falls on land inside a borough boundary.
  * Counts: points are assigned to the hexagon that contains them. Points on a
    kept hexagon's footprint whose centre is in the water are dropped; this is
    reported in the summary.
  * Gi*: binary weights, each hexagon plus its six touching neighbours that are
    also on land. z-scores are compared with a normal distribution (two-sided).
    Hot/cold classes use 90/95/99% confidence with a Benjamini-Hochberg false
    discovery rate correction, similar to ArcGIS Pro's Hot Spot Analysis with
    FDR. Results depend on the 500 m cell size and the neighbour definition.

Run from the project folder:  python3 scripts/hex_hotspots.py [cell_size_m]
"""

import json
import math
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CELL = float(sys.argv[1]) if len(sys.argv) > 1 else 500.0  # flat-to-flat, metres
R_HEX = CELL / math.sqrt(3)                                  # centre-to-corner
LAT0, LON0 = 40.7, -74.0
EARTH = 6_371_008.8
KX = EARTH * math.cos(math.radians(LAT0)) * math.pi / 180
KY = EARTH * math.pi / 180


def to_xy(lon, lat):
    return (lon - LON0) * KX, (lat - LAT0) * KY


def to_lonlat(x, y):
    return x / KX + LON0, y / KY + LAT0


def hex_of(x, y):
    """Axial (q, r) of the pointy-top hexagon containing planar point x, y."""
    q = (math.sqrt(3) / 3 * x - y / 3) / R_HEX
    r = (2 / 3 * y) / R_HEX
    cx, cz = q, r
    cy = -cx - cz
    rx, ry, rz = round(cx), round(cy), round(cz)
    dx, dy, dz = abs(rx - cx), abs(ry - cy), abs(rz - cz)
    if dx > dy and dx > dz:
        rx = -ry - rz
    elif dy > dz:
        ry = -rx - rz
    else:
        rz = -rx - ry
    return int(rx), int(rz)


def centre(q, r):
    return R_HEX * math.sqrt(3) * (q + r / 2), R_HEX * 1.5 * r


def corners(q, r):
    cx, cy = centre(q, r)
    pts = []
    for i in range(6):
        a = math.radians(60 * i - 30)
        lon, lat = to_lonlat(cx + R_HEX * math.cos(a), cy + R_HEX * math.sin(a))
        pts.append([round(lon, 6), round(lat, 6)])
    pts.append(pts[0])
    return pts


NEIGHBOURS = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, -1), (-1, 1)]


def load(path):
    return json.loads((ROOT / path).read_text())["features"]


# ---------------------------------------------------------------- land hexes
# Scan-line point-in-polygon: for each row of hexagon centres, intersect the
# horizontal line with every boundary edge and keep centres that fall inside
# an odd number of crossings (handles islands and holes).
boroughs = load("data/raw/nyc_borough_boundaries.geojson")
edges = []  # (borough, x1, y1, x2, y2)
ymin = ymax = None
for f in boroughs:
    name = f["properties"]["boroname"]
    for poly in f["geometry"]["coordinates"]:
        for ring in poly:
            pts = [to_xy(lon, lat) for lon, lat in ring]
            for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
                edges.append((name, x1, y1, x2, y2))
                lo, hi = min(y1, y2), max(y1, y2)
                ymin = lo if ymin is None else min(ymin, lo)
                ymax = hi if ymax is None else max(ymax, hi)

edges_by_row = defaultdict(list)
row_h = R_HEX * 1.5
for e in edges:
    _, x1, y1, x2, y2 = e
    for r in range(math.ceil(min(y1, y2) / row_h), math.floor(max(y1, y2) / row_h) + 1):
        edges_by_row[r].append(e)

land = {}  # (q, r) -> borough
for r, row_edges in edges_by_row.items():
    y = r * row_h
    crossings = defaultdict(list)
    for name, x1, y1, x2, y2 in row_edges:
        if (y1 <= y < y2) or (y2 <= y < y1):
            crossings[name].append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
    for name, xs in crossings.items():
        xs.sort()
        for a, b in zip(xs[0::2], xs[1::2]):
            # centres in this row: x = R*sqrt(3)*(q + r/2)
            step = R_HEX * math.sqrt(3)
            q0 = math.ceil(a / step - r / 2)
            q1 = math.floor(b / step - r / 2)
            for q in range(q0, q1 + 1):
                land[(q, r)] = name

# ---------------------------------------------------------------- counts
fields = ["licenses", "crimes", "assault", "theft", "robbery", "street_subway", "in_bar"]
# "street_subway": reports whose NYPD premises type is STREET or
# TRANSIT - NYC SUBWAY (what someone walking between a venue and the train
# could pass). "in_bar": premises type BAR/NIGHT CLUB.
STREET_SUBWAY = {"STREET", "TRANSIT - NYC SUBWAY"}
counts = {h: dict.fromkeys(fields, 0) for h in land}
dropped = defaultdict(int)
lic_dist = defaultdict(list)

for f in load("public/data/NYC_bar_candidates_subway.geojson"):
    h = hex_of(*to_xy(*f["geometry"]["coordinates"][:2]))
    if h in counts:
        counts[h]["licenses"] += 1
        lic_dist[h].append(f["properties"]["nearest_entrance_m"])
    else:
        dropped["licenses"] += 1

for f in load("data/raw/nypd_night_2026.geojson"):
    h = hex_of(*to_xy(*f["geometry"]["coordinates"][:2]))
    if h in counts:
        counts[h]["crimes"] += 1
        counts[h][f["properties"]["group"]] += 1
        premises = f["properties"].get("premises")
        if premises in STREET_SUBWAY:
            counts[h]["street_subway"] += 1
        elif premises == "BAR/NIGHT CLUB":
            counts[h]["in_bar"] += 1
    else:
        dropped["crimes"] += 1

# ---------------------------------------------------------------- Gi*
hexes = sorted(land)
n = len(hexes)


def gi_star(field):
    x = {h: counts[h][field] for h in hexes}
    mean = sum(x.values()) / n
    s = math.sqrt(sum(v * v for v in x.values()) / n - mean * mean)
    out = {}
    for (q, r) in hexes:
        nb = [(q, r)] + [(q + dq, r + dr) for dq, dr in NEIGHBOURS if (q + dq, r + dr) in land]
        w = len(nb)
        num = sum(x[h] for h in nb) - mean * w
        den = s * math.sqrt((n * w - w * w) / (n - 1))
        z = num / den if den else 0.0
        p = math.erfc(abs(z) / math.sqrt(2))
        out[(q, r)] = (z, p)
    return out


def fdr_classes(res):
    """Confidence bin per hexagon after Benjamini-Hochberg FDR at 10/5/1%."""
    ps = sorted(p for _, p in res.values())
    m = len(ps)

    def threshold(alpha):
        cut = 0.0
        for k, p in enumerate(ps, 1):
            if p <= alpha * k / m:
                cut = p
        return cut

    cuts = {99: threshold(0.01), 95: threshold(0.05), 90: threshold(0.10)}
    out = {}
    for h, (z, p) in res.items():
        level = next((lv for lv in (99, 95, 90) if p <= cuts[lv] and cuts[lv] > 0), 0)
        if level == 0:
            out[h] = "Not significant"
        else:
            out[h] = f"{'Hot' if z > 0 else 'Cold'} spot {level}%"
    return out


lic_gi = gi_star("licenses")
cri_gi = gi_star("crimes")
lic_cls = fdr_classes(lic_gi)
cri_cls = fdr_classes(cri_gi)

# ---------------------------------------------------------------- Spearman
def ranks(vals):
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    rk = [0.0] * len(vals)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        for k in range(i, j + 1):
            rk[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return rk


def pearson(a, b):
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    va = math.sqrt(sum((x - ma) ** 2 for x in a))
    vb = math.sqrt(sum((y - mb) ** 2 for y in b))
    return cov / (va * vb)


lic_vals = [counts[h]["licenses"] for h in hexes]
cri_vals = [counts[h]["crimes"] for h in hexes]
spearman = pearson(ranks(lic_vals), ranks(cri_vals))

# ---------------------------------------------------------------- output
features = []
for h in hexes:
    c = counts[h]
    d = sorted(lic_dist[h])
    features.append({
        "type": "Feature",
        "geometry": {"type": "Polygon", "coordinates": [corners(*h)]},
        "properties": {
            "hex_id": f"{h[0]}_{h[1]}",
            "borough": land[h],
            **c,
            "lic_z": round(lic_gi[h][0], 2),
            "lic_class": lic_cls[h],
            "crime_z": round(cri_gi[h][0], 2),
            "crime_class": cri_cls[h],
            "median_subway_m": d[len(d) // 2] if d else None,
            "overlap": {
                (True, True): "Both hot spots",
                (True, False): "Licensed premises hot spot only",
                (False, True): "Night crime hot spot only",
                (False, False): "Neither",
            }[(lic_cls[h].startswith("Hot"), cri_cls[h].startswith("Hot"))],
        },
    })

(ROOT / "public/data/nyc_hex.geojson").write_text(
    json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":"))
)


def share(hs, field):
    tot = sum(counts[h][field] for h in hexes)
    return round(100 * sum(counts[h][field] for h in hs) / tot, 1)


lic_hot = [h for h in hexes if lic_cls[h].startswith("Hot")]
cri_hot = [h for h in hexes if cri_cls[h].startswith("Hot")]
both_hot = [h for h in lic_hot if h in set(cri_hot)]
summary = {
    "cell_flat_to_flat_m": CELL,
    "hex_area_km2": round(3 * math.sqrt(3) / 2 * R_HEX ** 2 / 1e6, 4),
    "land_hexes": n,
    "points_dropped_outside_land_hexes": dict(dropped),
    "licenses_total_in_grid": sum(lic_vals),
    "crimes_total_in_grid": sum(cri_vals),
    "street_subway_total_in_grid": sum(counts[h]["street_subway"] for h in hexes),
    "in_bar_total_in_grid": sum(counts[h]["in_bar"] for h in hexes),
    "street_subway_in_license_hotspots_pct": share(lic_hot, "street_subway"),
    "in_bar_in_license_hotspots_pct": share(lic_hot, "in_bar"),
    "street_subway_percentiles_50_75_90_99_max": (lambda v: [v[int(len(v) * q)] for q in (0.5, 0.75, 0.9, 0.99)] + [v[-1]])(
        sorted(counts[h]["street_subway"] for h in hexes)),
    "hexes_with_any_license": sum(1 for v in lic_vals if v),
    "license_hotspot_hexes": len(lic_hot),
    "license_hotspot_area_pct": round(100 * len(lic_hot) / n, 1),
    "licenses_in_license_hotspots_pct": share(lic_hot, "licenses"),
    "crimes_in_license_hotspots_pct": share(lic_hot, "crimes"),
    "crime_hotspot_hexes": len(cri_hot),
    "crime_hotspot_area_pct": round(100 * len(cri_hot) / n, 1),
    "crimes_in_crime_hotspots_pct": share(cri_hot, "crimes"),
    "hexes_hot_for_both": len(both_hot),
    "both_hot_by_borough": {b: sum(1 for h in both_hot if land[h] == b) for b in sorted(set(land.values()))},
    "license_hot_only": len(lic_hot) - len(both_hot),
    "crime_hot_only": len(cri_hot) - len(both_hot),
    "licenses_in_both_hot_pct": share(both_hot, "licenses"),
    "crimes_in_both_hot_pct": share(both_hot, "crimes"),
    "median_subway_m_licenses_in_license_hotspots": sorted(
        d for h in lic_hot for d in lic_dist[h])[len([d for h in lic_hot for d in lic_dist[h]]) // 2],
    "median_subway_m_licenses_elsewhere": sorted(
        d for h in hexes if h not in set(lic_hot) for d in lic_dist[h])[
        len([d for h in hexes if h not in set(lic_hot) for d in lic_dist[h]]) // 2],
    "spearman_licenses_vs_crimes": round(spearman, 3),
    "license_classes": {k: sum(1 for v in lic_cls.values() if v == k) for k in sorted(set(lic_cls.values()))},
    "crime_classes": {k: sum(1 for v in cri_cls.values() if v == k) for k in sorted(set(cri_cls.values()))},
    "license_hotspots_by_borough": {b: sum(1 for h in lic_hot if land[h] == b) for b in sorted(set(land.values()))},
    "crime_hotspots_by_borough": {b: sum(1 for h in cri_hot if land[h] == b) for b in sorted(set(land.values()))},
}
(ROOT / "data/raw/hex_summary.json").write_text(json.dumps(summary, indent=2))
print(json.dumps(summary, indent=2))
