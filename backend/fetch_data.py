"""One-time script to fetch Hindmata (Dadar East, Mumbai) road network via OSMnx
and ground elevation via Google Earth Engine (COPERNICUS/DEM/GLO30).
Falls back to a clearly labelled assumed slope if Earth Engine is not signed in.
Saves output to backend/data/area.geojson so the app runs offline.
"""
import json
from pathlib import Path
import networkx as nx
import osmnx as ox
import config as c

DATA_DIR = Path(__file__).parent / "data"
OUT_FILE = DATA_DIR / "area.geojson"


def fetch_gee_elevations(points: list[tuple[float, float]]) -> tuple[list[float] | None, str]:
    """Sample COPERNICUS/DEM/GLO30 at (lat, lon) points. Returns (elevations_m, source_label)."""
    try:
        import ee
        ee.Initialize()
        dem = ee.ImageCollection("COPERNICUS/DEM/GLO30").select("DEM").mosaic()
        fc = ee.FeatureCollection([
            ee.Feature(ee.Geometry.Point([lon, lat]), {"idx": i})
            for i, (lat, lon) in enumerate(points)
        ])
        sampled = dem.sampleRegions(collection=fc, scale=30, geometries=False).getInfo()
        by_idx = {f["properties"]["idx"]: f["properties"]["DEM"] for f in sampled["features"]}
        if len(by_idx) == len(points):
            return [round(float(by_idx[i]), 2) for i in range(len(points))], "COPERNICUS/DEM/GLO30"
    except Exception as exc:
        print(f"[Earth Engine unavailable: {type(exc).__name__}] Using ASSUMED slope from config.py.")
    return None, "assumed_slope"


def assumed_elevation(lat: float, lon: float, center_lat: float, center_lon: float) -> float:
    """ASSUMED terrain model for Hindmata bowl when Earth Engine is not signed in.
    Models a low-lying basin near the centre/south-east outfall (~3.5 m MSL) rising to ~5.8 m MSL.
    """
    d_lat = (lat - center_lat) * 111_000
    d_lon = (lon - center_lon) * 105_000
    # Bowl depression around Hindmata junction + gentle slope down toward SE outfall
    dist_center = (d_lat ** 2 + d_lon ** 2) ** 0.5
    bowl = min(1.8, (dist_center / 500.0) * 1.8)
    slope = 0.4 * ((d_lat - d_lon) / 500.0)
    return round(max(c.ASSUMED_MIN_GROUND_M, c.ASSUMED_BASE_GROUND_M + bowl + slope), 2)


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    center_lat, center_lon = ox.geocode(c.AREA_QUERY)
    print(f"Geocoded '{c.AREA_QUERY}' -> ({center_lat:.6f}, {center_lon:.6f})")

    # Download ~1 sq km drive network (500 m radius)
    G = ox.graph_from_point((center_lat, center_lon), dist=c.AREA_RADIUS_M, network_type="drive")
    G_proj = ox.project_graph(G)
    G_cons = ox.consolidate_intersections(G_proj, rebuild_graph=True, tolerance=25, dead_ends=False)
    G_ll = ox.project_graph(G_cons, to_crs="EPSG:4326")
    G_u = ox.convert.to_undirected(G_ll)

    # Keep largest connected component
    largest_cc = max(nx.connected_components(G_u), key=len)
    G_u = G_u.subgraph(largest_cc).copy()

    # Collapse parallel edges (keep shortest) and remove self-loops
    G_simple = nx.Graph()
    for nid, data in G_u.nodes(data=True):
        G_simple.add_node(nid, lat=float(data["y"]), lon=float(data["x"]))

    for u, v, data in G_u.edges(data=True):
        if u == v:
            continue
        length = float(data.get("length", 80.0))
        if G_simple.has_edge(u, v) and G_simple[u][v]["length_m"] <= length:
            continue
        name = data.get("name")
        if isinstance(name, list):
            name = " / ".join(dict.fromkeys(str(x) for x in name))
        highway = data.get("highway", "road")
        if isinstance(highway, list):
            highway = highway[0]
        geom = data.get("geometry")
        if geom is not None:
            coords = [[round(float(x), 6), round(float(y), 6)] for x, y in geom.coords]
        else:
            coords = [
                [round(G_simple.nodes[u]["lon"], 6), round(G_simple.nodes[u]["lat"], 6)],
                [round(G_simple.nodes[v]["lon"], 6), round(G_simple.nodes[v]["lat"], 6)],
            ]
        G_simple.add_edge(
            u, v,
            length_m=round(max(20.0, length), 1),
            name=name or "Unnamed Road",
            highway=str(highway),
            coords=coords,
        )

    # Re-index nodes cleanly as N0, N1, ...
    node_list = list(G_simple.nodes())
    id_map = {old: f"N{i}" for i, old in enumerate(node_list)}
    pts = [(G_simple.nodes[n]["lat"], G_simple.nodes[n]["lon"]) for n in node_list]

    elevs, elev_source = fetch_gee_elevations(pts)
    if elevs is None:
        elevs = [assumed_elevation(lat, lon, center_lat, center_lon) for lat, lon in pts]

    features = []
    for i, old in enumerate(node_list):
        nid = id_map[old]
        lat, lon = pts[i]
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
            "properties": {
                "feature_type": "junction",
                "id": nid,
                "ground_m": elevs[i],
            },
        })

    # Identify outfall as lowest-elevation node
    outfall_idx = min(range(len(node_list)), key=lambda i: elevs[i])
    outfall_id = id_map[node_list[outfall_idx]]

    for idx, (u, v, edata) in enumerate(G_simple.edges(data=True)):
        is_main = edata["highway"] in ("primary", "secondary", "trunk", "primary_link", "secondary_link")
        features.append({
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": edata["coords"]},
            "properties": {
                "feature_type": "road",
                "id": f"R{idx}",
                "u": id_map[u],
                "v": id_map[v],
                "name": edata["name"],
                "highway": edata["highway"],
                "length_m": edata["length_m"],
                "is_main": is_main,
            },
        })

    geojson = {
        "type": "FeatureCollection",
        "metadata": {
            "area_name": c.AREA_NAME,
            "area_query": c.AREA_QUERY,
            "center": [round(center_lat, 6), round(center_lon, 6)],
            "radius_m": c.AREA_RADIUS_M,
            "outfall_node": outfall_id,
            "elevation_source": elev_source,
            "elevation_datum": c.ELEVATION_DATUM,
            "tide_datum": c.TIDE_DATUM,
            "cd_to_msl_offset_m": c.CD_TO_MSL_OFFSET_M,
            "node_count": len(node_list),
            "road_count": G_simple.number_of_edges(),
        },
        "features": features,
    }
    OUT_FILE.write_text(json.dumps(geojson, indent=2), encoding="utf-8")
    print(f"Saved {OUT_FILE}: {len(node_list)} junctions, {G_simple.number_of_edges()} roads, outfall={outfall_id}, elevation={elev_source}")


if __name__ == "__main__":
    main()
