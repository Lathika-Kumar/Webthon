"""One-time script to fetch Hindmata (Dadar East, Mumbai) road network via OSMnx
and ground elevation via Google Earth Engine (COPERNICUS/DEM/GLO30).
Falls back to a clearly labelled assumed downhill slope if Earth Engine is not signed in.
Saves output to backend/data/area.geojson so the app runs offline.
"""
import heapq
import json
from pathlib import Path
import networkx as nx
import osmnx as ox
import config as c

DATA_DIR = Path(__file__).parent / "data"
OUT_FILE = DATA_DIR / "area.geojson"


def fetch_gee_elevations(points: list[tuple[float, float]]) -> tuple[list[float] | None, str]:
    """Sample FABDEM (buildings/trees removed, CC BY-NC-SA 4.0, Hawker et al. 2022) via Earth Engine.
    Falls back to COPERNICUS/DEM/GLO30 if FABDEM is unavailable, or assumed_slope if not signed in.
    """
    try:
        import ee
        ee.Initialize()
        fc = ee.FeatureCollection([
            ee.Feature(ee.Geometry.Point([lon, lat]), {"idx": i})
            for i, (lat, lon) in enumerate(points)
        ])
        for asset, band, label in [
            ("projects/sat-io/open-datasets/FABDEM", "b1", "FABDEM (CC BY-NC-SA 4.0)"),
            ("COPERNICUS/DEM/GLO30_2024_1", "DEM", "COPERNICUS/DEM/GLO30"),
        ]:
            try:
                dem = ee.ImageCollection(asset).select(band).mosaic()
                sampled = dem.sampleRegions(collection=fc, scale=30, geometries=False).getInfo()
                by_idx = {f["properties"]["idx"]: f["properties"][band] for f in sampled["features"]}
                if len(by_idx) == len(points):
                    elevs = [round(float(by_idx[i]), 2) for i in range(len(points))]
                    print(f"{label} elevations: min={min(elevs)} m, max={max(elevs)} m")
                    return elevs, label
            except Exception as exc:
                print(f"[{asset} unavailable: {type(exc).__name__}] Trying next source...")
    except Exception as exc:
        print(f"[Earth Engine unavailable: {type(exc).__name__}] Using ASSUMED downhill slope from config.py.")
    return None, "assumed_slope"


def dijkstra_from_outfall(nodes: dict, edges: list[tuple[str, str, float]], outfall: str) -> dict[str, float]:
    """Compute shortest-path distance (m) from the outfall along the road network."""
    adj = {n: [] for n in nodes}
    for u, v, length_m in edges:
        adj[u].append((v, length_m))
        adj[v].append((u, length_m))
    dist_m = {outfall: 0.0}
    pq = [(0.0, outfall)]
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist_m.get(u, 1e18):
            continue
        for v, w in adj[u]:
            if d + w < dist_m.get(v, 1e18):
                dist_m[v] = d + w
                heapq.heappush(pq, (d + w, v))
    return dist_m


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    center_lat, center_lon = ox.geocode(c.AREA_QUERY)
    print(f"Geocoded '{c.AREA_QUERY}' -> ({center_lat:.6f}, {center_lon:.6f})")

    G = ox.graph_from_point((center_lat, center_lon), dist=c.AREA_RADIUS_M, network_type="drive")
    G_proj = ox.project_graph(G)
    G_cons = ox.consolidate_intersections(G_proj, rebuild_graph=True, tolerance=25, dead_ends=False)
    G_ll = ox.project_graph(G_cons, to_crs="EPSG:4326")
    G_u = ox.convert.to_undirected(G_ll)

    largest_cc = max(nx.connected_components(G_u), key=len)
    G_u = G_u.subgraph(largest_cc).copy()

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

    node_list = list(G_simple.nodes())
    id_map = {old: f"N{i}" for i, old in enumerate(node_list)}
    pts = [(G_simple.nodes[n]["lat"], G_simple.nodes[n]["lon"]) for n in node_list]

    nodes_dict = {id_map[old]: {"lat": pts[i][0], "lon": pts[i][1]} for i, old in enumerate(node_list)}
    edge_tuples = [(id_map[u], id_map[v], edata["length_m"]) for u, v, edata in G_simple.edges(data=True)]

    elevs, elev_source = fetch_gee_elevations(pts)
    if elevs is not None:
        elev_map = {id_map[old]: elevs[i] for i, old in enumerate(node_list)}
        outfall_id = min(elev_map, key=elev_map.get)
        dist_m = dijkstra_from_outfall(nodes_dict, edge_tuples, outfall_id)
    else:
        # Pick SE-most junction near Hindmata as outfall, then slope all roads downhill toward it
        outfall_id = min(nodes_dict, key=lambda nid: (nodes_dict[nid]["lat"] - center_lat) - (nodes_dict[nid]["lon"] - center_lon))
        dist_m = dijkstra_from_outfall(nodes_dict, edge_tuples, outfall_id)
        elev_map = {
            nid: round(c.ASSUMED_BASE_GROUND_M + c.ASSUMED_SLOPE_M_PER_M * dist_m[nid], 2)
            for nid in nodes_dict
        }

    features = []
    for nid, nd in nodes_dict.items():
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [round(nd["lon"], 6), round(nd["lat"], 6)]},
            "properties": {
                "feature_type": "junction",
                "id": nid,
                "ground_m": elev_map[nid],
                "dist_outfall_m": round(dist_m[nid], 1),
            },
        })

    for idx, (u_old, v_old, edata) in enumerate(G_simple.edges(data=True)):
        u, v = id_map[u_old], id_map[v_old]
        coords = list(edata["coords"])
        # Orient pipe strictly downhill toward outfall
        if (elev_map[u], dist_m[u]) < (elev_map[v], dist_m[v]):
            u, v = v, u
            coords.reverse()
        is_main = edata["highway"] in ("primary", "secondary", "trunk", "primary_link", "secondary_link")
        features.append({
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": coords},
            "properties": {
                "feature_type": "road",
                "id": f"R{idx}",
                "u": u,
                "v": v,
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
