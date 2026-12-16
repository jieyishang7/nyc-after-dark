"""Make a black copy of the course basemap style.

Input:  public/style.json       (course template: OSM Liberty via MapTiler)
Output: public/style-dark.json  (same tiles, layers and labels; dark colours)

MapLibre draws the basemap from the style's "layers" list. Each layer has a
"paint" block with its colours (background-color, fill-color, line-color,
text-color ...). This script keeps every layer and only swaps those colours,
chosen by the layer's id. To tweak a colour, change it in PALETTE or RULES
below and run the script again:

    python3 scripts/make_dark_style.py
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
style = json.loads((ROOT / "public/style.json").read_text())

PALETTE = {
    # Black palette: near-black land and water, grey roads, soft grey labels.
    "land": "#1a1b20",        # background
    "landuse": "#1c1d22",     # residential etc.
    "green": "#18201b",       # parks, grass, wood
    "green_line": "#151c17",
    "water": "#050608",
    "waterway": "#0a0c10",
    "airport": "#111114",
    "runway": "#1e1f23",
    "building": "#2f3137",
    "building_line": "#3a3c43",
    "casing": "#1a1b20",
    "road_minor": "#1f2024",
    "road_mid": "#2c2e33",
    "road_major": "#3b3e45",
    "road_motorway": "#4d5059",
    "rail": "#26282d",
    "boundary": "#45474f",
    "label": "#8a8c94",
    "label_strong": "#c2c4cb",
    "label_water": "#4a5a6e",
    "label_transit": "#7aa7e6",
    "halo": "rgba(0, 0, 0, 0.9)",
}

# (substring of layer id, {paint property: palette key}); first match wins.
RULES = [
    ("background", {"background-color": "land"}),
    ("park_outline", {"line-color": "green_line"}),
    ("park", {"fill-color": "green", "fill-outline-color": "green_line"}),
    ("landcover", {"fill-color": "green"}),
    ("landuse_residential", {"fill-color": "landuse"}),
    ("landuse", {"fill-color": "landuse"}),
    ("waterway", {"line-color": "waterway"}),
    ("water_name", {"text-color": "label_water", "text-halo-color": "halo"}),
    ("water", {"fill-color": "water"}),
    ("aeroway_fill", {"fill-color": "airport"}),
    ("aeroway", {"line-color": "runway"}),
    ("casing", {"line-color": "casing"}),
    ("rail", {"line-color": "rail"}),
    ("motorway", {"line-color": "road_motorway"}),
    ("trunk_primary", {"line-color": "road_major"}),
    ("secondary_tertiary", {"line-color": "road_mid"}),
    ("_link", {"line-color": "road_mid"}),
    ("bridge_street", {"line-color": "road_minor"}),
    ("minor", {"line-color": "road_minor"}),
    ("service_track", {"line-color": "road_minor"}),
    ("path_pedestrian", {"line-color": "road_minor"}),
    ("building-3d", {"fill-extrusion-color": "building"}),
    ("building", {"fill-color": "building", "fill-outline-color": "building_line"}),
    ("boundary", {"line-color": "boundary"}),
    ("poi_transit", {"text-color": "label_transit", "text-halo-color": "halo"}),
    ("poi", {"text-color": "label", "text-halo-color": "halo"}),
    ("road_label", {"text-color": "label", "text-halo-color": "halo"}),
    ("place_city", {"text-color": "label_strong", "text-halo-color": "halo"}),
    ("place", {"text-color": "label", "text-halo-color": "halo"}),
    ("state", {"text-color": "label", "text-halo-color": "halo"}),
    ("country", {"text-color": "label_strong", "text-halo-color": "halo"}),
    ("continent", {"text-color": "label", "text-halo-color": "halo"}),
]

# Roads stay visible. HIDE_LAYERS lists layers to switch off: "road_shield"
# is the highway number badges (278, 495, I-95 ...). Set HIDE_ROADS = True to
# hide every road-related layer (streets, highways, rail, road names) instead.
HIDE_ROADS = False
ROAD_SOURCE_LAYERS = {"transportation", "transportation_name"}
HIDE_LAYERS = {"road_shield", "building-3d", "poi_z14", "poi_z15", "poi_z16", "poi_transit"}  # highway badges, 3D buildings (flat footprints stay), shop/restaurant/bus icons

unmatched = []
hidden = 0
for layer in style["layers"]:
    lid = layer["id"]
    paint = layer.setdefault("paint", {})
    if lid in HIDE_LAYERS or (HIDE_ROADS and layer.get("source-layer") in ROAD_SOURCE_LAYERS):
        layer.setdefault("layout", {})["visibility"] = "none"
        hidden += 1
    if layer["type"] == "raster":
        # Shaded-relief raster (low zooms only) is too bright on a dark map.
        paint["raster-opacity"] = 0.15
        continue
    if lid == "building":
        # OSM Liberty draws flat footprints only up to zoom 14 and 3D extrusions
        # after that. 3D is hidden (HIDE_LAYERS), so keep the flat layer at all zooms.
        layer.pop("maxzoom", None)
    if lid == "landcover_wetland":
        # Wetlands are drawn with a light marsh-icon image (fill-pattern), which
        # stays bright on a dark map. Replace the image with a plain dark green.
        paint.pop("fill-pattern", None)
        paint["fill-color"] = PALETTE["green"]
        paint["fill-opacity"] = 1
        continue
    if lid == "road_area_pattern":
        # Pedestrian plazas are drawn with a white hatch image from the sprite
        # (fill-pattern), which a colour change cannot recolour; fade it out.
        paint["fill-opacity"] = 0.06
        continue
    rule = next((props for key, props in RULES if key in lid), None)
    if rule is None:
        if any("color" in k for k in paint):
            unmatched.append(lid)
        continue
    for prop, key in rule.items():
        if prop in paint or prop.endswith("-color"):
            paint[prop] = PALETTE[key]
    if layer["type"] == "symbol" and lid.startswith("poi"):
        paint["icon-opacity"] = 0.3  # dim POI icons (bus stops, shops)
    if lid == "road_shield":
        paint["icon-opacity"] = 0.5

style["name"] = "OSM Liberty (dark, NYC / After Dark)"
(ROOT / "public/style-dark.json").write_text(json.dumps(style, indent=1))
print(f"Wrote public/style-dark.json ({len(style['layers'])} layers, {hidden} layers hidden)")
if unmatched:
    print("Layers with colours not changed:", unmatched)
