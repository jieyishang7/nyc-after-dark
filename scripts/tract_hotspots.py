"""Census-tract counts, densities and Getis-Ord Gi* hot spots for NYC.

Inputs (all in this project):
  data/raw/nyc_census_tracts_2020.geojson        2020 Census Tracts, water excluded
                                                 (NYC Open Data 63ge-mke6; 2,325 tracts)
  public/data/NYC_bar_candidates_subway.geojson  NYSLA licensed premises (+ subway distance)
  data/raw/nypd_night_2026.geojson               NYPD night complaints, Jan-Sep 2026
  data/raw/noise_night_2026.geojson              311 night noise, commercial + street, Jan-Sep 2026
Output:
  public/data/nyc_tracts.geojson                 one (simplified) polygon per tract
  data/raw/tract_summary.json                    numbers used in the text

Method
  * Points are assigned to the tract polygon that contains them.
  * Tracts differ a lot in size, so maps and hot spots use DENSITY
    (count per km2 of tract land area), not raw counts.
  * Gi*: queen contiguity (tracts sharing at least one boundary vertex) plus
    the tract itself, binary weights; two-sided normal p-values; 90/95/99%
    classes after a Benjamini-Hochberg false discovery rate correction.
    Results depend on the tract geography (modifiable areal unit problem).
  * Spearman rank correlation between tract densities is reported without a
    p-value: neighbouring tracts are not independent.

Run from the project folder:  python3 scripts/tract_hotspots.py
"""

import json
import math
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KX = 6_371_008.8 * math.cos(math.radians(40.7)) * math.pi / 180
KY = 6_371_008.8 * math.pi / 180
CELL = 500.0  # spatial index cell, metres


def load(path):
    return json.loads((ROOT / path).read_text())["features"]


def to_xy(lon, lat):
    return lon * KX, lat * KY


# ------------------------------------------------------------------ tracts
tracts = []
for f in load("data/raw/nyc_census_tracts_2020.geojson"):
    p = f["properties"]
    polys = [[[to_xy(*c[:2]) for c in ring] for ring in poly] for poly in f["geometry"]["coordinates"]]
    area = 0.0
    for poly in polys:
        for k, ring in enumerate(poly):
            a = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:])) / 2
            area += abs(a) if k == 0 else -abs(a)
    xs = [x for poly in polys for x, _ in poly[0]]
    ys = [y for poly in polys for _, y in poly[0]]
    tracts.append({
        "id": p["boroct2020"], "geoid": p["geoid"], "label": p["ctlabel"],
        "borough": p["boroname"], "nta": p["ntaname"],
        "polys": polys, "area_km2": area / 1e6,
        "bbox": (min(xs), min(ys), max(xs), max(ys)),
        "raw": f["geometry"]["coordinates"],
    })

grid = defaultdict(list)
for i, t in enumerate(tracts):
    x0, y0, x1, y1 = t["bbox"]
    for gx in range(int(x0 // CELL), int(x1 // CELL) + 1):
        for gy in range(int(y0 // CELL), int(y1 // CELL) + 1):
            grid[(gx, gy)].append(i)


def inside_ring(x, y, ring):
    c = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            c = not c
    return c


def tract_of(lon, lat):
    x, y = to_xy(lon, lat)
    for i in grid.get((int(x // CELL), int(y // CELL)), []):
        x0, y0, x1, y1 = tracts[i]["bbox"]
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            continue
        for poly in tracts[i]["polys"]:
            if inside_ring(x, y, poly[0]) and not any(inside_ring(x, y, h) for h in poly[1:]):
                return i
    return None


# ------------------------------------------------------------------ counts
FIELDS = ["licenses", "crimes", "assault", "theft", "robbery", "street_subway", "in_bar",
          "noise", "noise_commercial", "noise_street"]
counts = [dict.fromkeys(FIELDS, 0) for _ in tracts]
dropped = defaultdict(int)
lic_dist = defaultdict(list)

for f in load("public/data/NYC_bar_candidates_subway.geojson"):
    i = tract_of(*f["geometry"]["coordinates"][:2])
    if i is None:
        dropped["licenses"] += 1
        continue
    counts[i]["licenses"] += 1
    lic_dist[i].append(f["properties"]["nearest_entrance_m"])

for f in load("data/raw/nypd_night_2026.geojson"):
    i = tract_of(*f["geometry"]["coordinates"][:2])
    if i is None:
        dropped["crimes"] += 1
        continue
    c = counts[i]
    c["crimes"] += 1
    c[f["properties"]["group"]] += 1
    prem = f["properties"].get("premises")
    if prem in {"STREET", "TRANSIT - NYC SUBWAY"}:
        c["street_subway"] += 1
    elif prem == "BAR/NIGHT CLUB":
        c["in_bar"] += 1

for f in load("data/raw/noise_night_2026.geojson"):
    i = tract_of(*f["geometry"]["coordinates"][:2])
    if i is None:
        dropped["noise"] += 1
        continue
    counts[i]["noise"] += 1
    counts[i]["noise_" + f["properties"]["type"]] += 1

n = len(tracts)


def density(i, field):
    a = tracts[i]["area_km2"]
    return counts[i][field] / a if a > 0 else 0.0


# ------------------------------------------------------------------ neighbours (queen)
vertex_owner = defaultdict(set)
for i, t in enumerate(tracts):
    for poly in t["raw"]:
        for ring in poly:
            for lon, lat in ring:
                vertex_owner[(round(lon, 6), round(lat, 6))].add(i)
neighbours = [set() for _ in tracts]
for owners in vertex_owner.values():
    if len(owners) > 1:
        for i in owners:
            neighbours[i] |= owners - {i}


def gi_star(values):
    mean = sum(values) / n
    s = math.sqrt(sum(v * v for v in values) / n - mean * mean)
    out = []
    for i in range(n):
        nb = [i] + sorted(neighbours[i])
        w = len(nb)
        num = sum(values[j] for j in nb) - mean * w
        den = s * math.sqrt((n * w - w * w) / (n - 1))
        z = num / den if den else 0.0
        out.append((z, math.erfc(abs(z) / math.sqrt(2))))
    return out


def fdr_classes(res):
    ps = sorted(p for _, p in res)

    def threshold(alpha):
        cut = 0.0
        for k, p in enumerate(ps, 1):
            if p <= alpha * k / n:
                cut = p
        return cut

    cuts = {lv: threshold(a) for lv, a in ((99, 0.01), (95, 0.05), (90, 0.10))}
    out = []
    for z, p in res:
        lv = next((lv for lv in (99, 95, 90) if cuts[lv] > 0 and p <= cuts[lv]), 0)
        out.append("Not significant" if lv == 0 else f"{'Hot' if z > 0 else 'Cold'} spot {lv}%")
    return out


lic_den = [density(i, "licenses") for i in range(n)]
cri_den = [density(i, "crimes") for i in range(n)]
noi_den = [density(i, "noise") for i in range(n)]
lic_gi, cri_gi, noi_gi = gi_star(lic_den), gi_star(cri_den), gi_star(noi_den)
lic_cls, cri_cls, noi_cls = fdr_classes(lic_gi), fdr_classes(cri_gi), fdr_classes(noi_gi)


def ranks(vals):
    order = sorted(range(len(vals)), key=lambda k: vals[k])
    rk, i = [0.0] * len(vals), 0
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
    return cov / math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))


spearman = lambda a, b: round(pearson(ranks(a), ranks(b)), 3)


# ------------------------------------------------------------------ simplify for the web
def simplify(ring, tol=5.0):
    pts = [to_xy(*c[:2]) for c in ring]
    if len(pts) < 6:
        return [[round(c[0], 6), round(c[1], 6)] for c in ring]
    last = len(pts) - 1
    far = max(range(1, last), key=lambda k: math.dist(pts[0], pts[k]))
    keep, stack = {0, far, last}, [(0, far), (far, last)]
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
    out = [[round(ring[k][0], 6), round(ring[k][1], 6)] for k in sorted(keep)]
    return out if len(out) >= 4 else [[round(c[0], 6), round(c[1], 6)] for c in ring]


OVERLAP = {(True, True): "Both hot spots", (True, False): "Licensed premises hot spot only",
           (False, True): "Night crime hot spot only", (False, False): "Neither"}
features = []
for i, t in enumerate(tracts):
    c = counts[i]
    d = sorted(lic_dist[i])
    lh, ch = lic_cls[i].startswith("Hot"), cri_cls[i].startswith("Hot")
    features.append({
        "type": "Feature",
        "geometry": {"type": "MultiPolygon",
                     "coordinates": [[simplify(r) for r in poly] for poly in t["raw"]]},
        "properties": {
            "tract": t["label"], "geoid": t["geoid"], "borough": t["borough"], "nta": t["nta"],
            "area_km2": round(t["area_km2"], 3),
            **c,
            "lic_per_km2": round(lic_den[i], 1),
            "crime_per_km2": round(cri_den[i], 1),
            "noise_per_km2": round(noi_den[i], 1),
            "street_subway_per_km2": round(density(i, "street_subway"), 1),
            # Imperial versions for the map (1 km2 = 0.386102 mi2; 1 m = 3.28084 ft).
            # Gi* results are unchanged by the unit: z-scores do not depend on scale.
            "area_mi2": round(t["area_km2"] * 0.386102, 3),
            "lic_per_mi2": round(lic_den[i] / 0.386102),
            "crime_per_mi2": round(cri_den[i] / 0.386102),
            "street_subway_per_mi2": round(density(i, "street_subway") / 0.386102),
            "median_subway_ft": round(d[len(d) // 2] * 3.28084) if d else None,
            "lic_z": round(lic_gi[i][0], 2), "lic_class": lic_cls[i],
            "crime_z": round(cri_gi[i][0], 2), "crime_class": cri_cls[i],
            "noise_z": round(noi_gi[i][0], 2), "noise_class": noi_cls[i],
            "overlap": OVERLAP[(lh, ch)],
            "median_subway_m": d[len(d) // 2] if d else None,
        },
    })
(ROOT / "public/data/nyc_tracts.geojson").write_text(
    json.dumps({"type": "FeatureCollection", "features": features}, separators=(",", ":")))

# ------------------------------------------------------------------ summary
total_area = sum(t["area_km2"] for t in tracts)


def share(idx, field):
    tot = sum(c[field] for c in counts)
    return round(100 * sum(counts[i][field] for i in idx) / tot, 1) if tot else 0.0


def area_pct(idx):
    return round(100 * sum(tracts[i]["area_km2"] for i in idx) / total_area, 1)


lic_hot = [i for i in range(n) if lic_cls[i].startswith("Hot")]
cri_hot = [i for i in range(n) if cri_cls[i].startswith("Hot")]
noi_hot = [i for i in range(n) if noi_cls[i].startswith("Hot")]
both = [i for i in lic_hot if i in set(cri_hot)]
by_boro = lambda idx: {b: sum(1 for i in idx if tracts[i]["borough"] == b)
                       for b in sorted({t["borough"] for t in tracts})}


def pct(vals, qs=(0.5, 0.75, 0.9, 0.99)):
    v = sorted(vals)
    return [round(v[min(len(v) - 1, int(len(v) * q))], 1) for q in qs] + [round(v[-1], 1)]


top = sorted(range(n), key=lambda i: (-lic_den[i], -counts[i]["licenses"]))
top10 = [{"nta": tracts[i]["nta"], "tract": tracts[i]["label"], "borough": tracts[i]["borough"],
          "licenses": counts[i]["licenses"], "lic_per_km2": round(lic_den[i], 1),
          "lic_per_mi2": round(lic_den[i] / 0.386102),
          "crimes": counts[i]["crimes"], "noise": counts[i]["noise"]}
         for i in [k for k in top if counts[k]["licenses"] >= 5][:10]]
summary = {
    "tracts": n, "land_area_km2": round(total_area, 1),
    "tracts_without_neighbours": sum(1 for s in neighbours if not s),
    "points_not_in_any_tract": dict(dropped),
    "totals": {f: sum(c[f] for c in counts) for f in FIELDS},
    "license_hot_tracts": len(lic_hot), "license_hot_area_pct": area_pct(lic_hot),
    "licenses_in_license_hot_pct": share(lic_hot, "licenses"),
    "crimes_in_license_hot_pct": share(lic_hot, "crimes"),
    "street_subway_in_license_hot_pct": share(lic_hot, "street_subway"),
    "noise_in_license_hot_pct": share(lic_hot, "noise"),
    "noise_commercial_in_license_hot_pct": share(lic_hot, "noise_commercial"),
    "in_bar_in_license_hot_pct": share(lic_hot, "in_bar"),
    "crime_hot_tracts": len(cri_hot), "crime_hot_area_pct": area_pct(cri_hot),
    "crimes_in_crime_hot_pct": share(cri_hot, "crimes"),
    "noise_hot_tracts": len(noi_hot), "noise_hot_area_pct": area_pct(noi_hot),
    "both_hot_tracts": len(both),
    "license_hot_only": len(lic_hot) - len(both), "crime_hot_only": len(cri_hot) - len(both),
    "noise_hot_and_license_hot": len([i for i in noi_hot if i in set(lic_hot)]),
    "spearman_density_licenses_crimes": spearman(lic_den, cri_den),
    "spearman_density_licenses_noise": spearman(lic_den, noi_den),
    "spearman_density_crimes_noise": spearman(cri_den, noi_den),
    "license_hot_by_borough": by_boro(lic_hot), "crime_hot_by_borough": by_boro(cri_hot),
    "noise_hot_by_borough": by_boro(noi_hot), "both_hot_by_borough": by_boro(both),
    "median_subway_m_in_license_hot": (lambda v: v[len(v) // 2])(sorted(d for i in lic_hot for d in lic_dist[i])),
    "median_subway_m_elsewhere": (lambda v: v[len(v) // 2])(sorted(d for i in range(n) if i not in set(lic_hot) for d in lic_dist[i])),
    "per_mi2_percentiles_25_50_75_90_99_max": {
        k: (lambda v: [round(v[min(len(v) - 1, int(len(v) * q))]) for q in (0.25, 0.5, 0.75, 0.9, 0.99)] + [round(v[-1])])(
            sorted(x / 0.386102 for x in vals))
        for k, vals in {"crime": cri_den, "licenses": lic_den,
                        "street_subway": [density(i, "street_subway") for i in range(n)]}.items()},
    "median_subway_ft_in_license_hot": round((lambda v: v[len(v) // 2])(sorted(d for i in lic_hot for d in lic_dist[i])) * 3.28084),
    "median_subway_ft_elsewhere": round((lambda v: v[len(v) // 2])(sorted(d for i in range(n) if i not in set(lic_hot) for d in lic_dist[i])) * 3.28084),
    "density_percentiles_50_75_90_99_max": {
        "lic_per_km2": pct(lic_den), "crime_per_km2": pct(cri_den), "noise_per_km2": pct(noi_den),
        "street_subway_per_km2": pct([density(i, "street_subway") for i in range(n)]),
        "assault_per_km2": pct([density(i, "assault") for i in range(n)]),
        "theft_per_km2": pct([density(i, "theft") for i in range(n)]),
        "robbery_per_km2": pct([density(i, "robbery") for i in range(n)]),
    },
    "top10_by_license_density_min5": top10,
    "classes": {"lic": {k: lic_cls.count(k) for k in set(lic_cls)},
                "crime": {k: cri_cls.count(k) for k in set(cri_cls)},
                "noise": {k: noi_cls.count(k) for k in set(noi_cls)}},
}
(ROOT / "data/raw/tract_summary.json").write_text(json.dumps(summary, indent=2))
print(json.dumps(summary, indent=2))
