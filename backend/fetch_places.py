"""One-time script to fetch real hospitals, schools, and elder homes around
Hindmata, Dadar East, Mumbai from OpenStreetMap via OSMnx.
Saves output to backend/data/vulnerable_places.geojson so the app runs offline.
"""
import json
from pathlib import Path
import osmnx as ox
import config as c
import model

OUT_FILE = Path(__file__).parent / "data" / "vulnerable_places.geojson"


def classify_place(tags: dict) -> str | None:
    amenity = str(tags.get("amenity") or "").lower()
    soc = str(tags.get("social_facility") or "").lower()
    soc_for = str(tags.get("social_facility:for") or "").lower()
    healthcare = str(tags.get("healthcare") or "").lower()
    if amenity in ("hospital", "clinic") or healthcare in ("hospital", "clinic"):
        return "hospital"
    if amenity in ("school", "college", "kindergarten"):
        return "school"
    if amenity == "nursing_home" or soc in ("nursing_home", "assisted_living", "group_home") or "elder" in soc_for or "senior" in soc_for:
        return "elder_home"
    return None


def main():
    meta, _, _, _ = model.load_area()
    lat, lon = float(meta["center"][0]), float(meta["center"][1])
    tags = {
        "amenity": ["hospital", "clinic", "school", "kindergarten", "nursing_home", "social_facility"],
        "healthcare": ["hospital", "clinic"],
        "social_facility": ["nursing_home", "assisted_living", "group_home"],
    }
    gdf = ox.features_from_point((lat, lon), tags=tags, dist=600)
    features = []
    seen = set()

    for idx, row in gdf.iterrows():
        row_tags = row.to_dict()
        cat = classify_place(row_tags)
        if not cat:
            continue
        geom = row.geometry
        if geom is None or geom.is_empty:
            continue
        pt = geom.centroid
        plat, plon = round(float(pt.y), 6), round(float(pt.x), 6)
        raw_name = row_tags.get("name")
        name = str(raw_name).strip() if raw_name and str(raw_name).lower() != "nan" else f"Unnamed {cat.replace('_', ' ')}"
        key = (cat, name.lower(), round(plat, 4), round(plon, 4))
        if key in seen:
            continue
        seen.add(key)
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [plon, plat]},
            "properties": {
                "id": f"VP{len(features)}",
                "name": name,
                "category": cat,
                "source": "OpenStreetMap (ODbL)",
            },
        })

    counts = {cat: sum(1 for f in features if f["properties"]["category"] == cat) for cat in ("hospital", "school", "elder_home")}
    geojson = {
        "type": "FeatureCollection",
        "metadata": {
            "area_name": c.AREA_NAME,
            "center": [lat, lon],
            "radius_m": 600,
            "source": "OpenStreetMap via OSMnx (ODbL)",
            "counts": counts,
            "total": len(features),
        },
        "features": features,
    }
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(geojson, indent=2), encoding="utf-8")
    print(f"Saved {OUT_FILE}: {len(features)} places -> {counts}")


if __name__ == "__main__":
    main()
