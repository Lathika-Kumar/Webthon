"""Builds a SWMM input file from saved Hindmata road/elevation data, runs it and explains the result."""
import json
import tempfile
import threading
from functools import lru_cache
from pathlib import Path
from pyswmm import Simulation, Nodes
import config as c

LOCK = threading.Lock()  # SWMM allows one simulation at a time per process
DATA_FILE = Path(__file__).parent / "data" / "area.geojson"


@lru_cache(maxsize=1)
def load_area():
    """Load offline road and junction data from backend/data/area.geojson."""
    raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    meta = raw["metadata"]
    nodes = {}
    pipes = {}
    for feat in raw["features"]:
        p = feat["properties"]
        if p["feature_type"] == "junction":
            lon, lat = feat["geometry"]["coordinates"]
            nodes[p["id"]] = {"ground": float(p["ground_m"]), "pos": [lat, lon]}
        elif p["feature_type"] == "road":
            pipes[p["id"]] = {
                "u": p["u"],
                "v": p["v"],
                "name": p["name"],
                "highway": p["highway"],
                "length_m": float(p["length_m"]),
                "diam": c.MAIN_DIAMETER_M if p.get("is_main") else c.PIPE_DIAMETER_M,
                "coords": feat["geometry"]["coordinates"],  # [[lon, lat], ...]
            }
    outfall = meta["outfall_node"]
    # Pick up to SILTED_COUNT main/central named roads as assumed silted drains
    candidates = sorted(
        pipes.items(),
        key=lambda kv: (not kv[1]["diam"] == c.MAIN_DIAMETER_M, kv[1]["name"] == "Unnamed Road", kv[0]),
    )
    silted = [pid for pid, _ in candidates[: c.SILTED_COUNT]]
    return meta, nodes, pipes, outfall, silted


def inp_text(rain: int, tide_cd: float, blocks: dict[str, int]) -> str:
    _, nodes, pipes, outfall, _ = load_area()
    low = min(n["ground"] for n in nodes.values()) - c.DRAIN_DEPTH_M
    tide_msl = tide_cd + c.CD_TO_MSL_OFFSET_M
    end = c.STORM_HOURS + 1

    L = [
        "[OPTIONS]",
        "FLOW_UNITS CMS",
        "INFILTRATION HORTON",
        "FLOW_ROUTING DYNWAVE",
        "START_DATE 01/01/2026",
        "START_TIME 00:00:00",
        "END_DATE 01/01/2026",
        f"END_TIME {end:02d}:00:00",
        "REPORT_STEP 00:05:00",
        "WET_STEP 00:01:00",
        "DRY_STEP 00:05:00",
        "ROUTING_STEP 10",
        "ALLOW_PONDING NO",
        "[RAINGAGES]",
        "G INTENSITY 0:05 1.0 TIMESERIES T",
        "[TIMESERIES]",
        f"T 0:00 {rain}",
        f"T {c.STORM_HOURS}:00 0",
        "[SUBCATCHMENTS]",
    ]
    L += [f"S{n} G {n} {c.CATCHMENT_HA} {c.IMPERVIOUS_PCT} 120 1 0" for n in nodes]
    L += ["[SUBAREAS]"] + [f"S{n} 0.015 0.1 1 3 25 OUTLET" for n in nodes]
    L += ["[INFILTRATION]"] + [f"S{n} 50 5 4 7 0" for n in nodes]
    L += ["[JUNCTIONS]"] + [
        f"{n} {v['ground'] - c.DRAIN_DEPTH_M:.2f} {c.DRAIN_DEPTH_M} 0 0 0"
        for n, v in nodes.items()
    ]
    L += [
        "[OUTFALLS]",
        f"SEA {low - 0.3:.2f} FIXED {tide_msl:.2f} NO",
        "[CONDUITS]",
    ]
    L += [
        f"{pid} {p['u']} {p['v']} {p['length_m']:.1f} 0.013 0 0"
        for pid, p in pipes.items()
    ]
    L += [f"OUT {outfall} SEA {c.OUTFALL_LENGTH_M:.1f} 0.013 0 0", "[XSECTIONS]"]
    for pid, p in pipes.items():
        d_eff = p["diam"] * (1 - 0.8 * blocks.get(pid, 0) / 100)
        L.append(f"{pid} CIRCULAR {d_eff:.3f} 0 0 0 1")
    L.append(f"OUT CIRCULAR {c.MAIN_DIAMETER_M:.3f} 0 0 0 1")
    return "\n".join(L) + "\n"


@lru_cache(maxsize=512)
def _run(rain: int, tide_cd: float, blocks: tuple[tuple[str, int], ...]) -> dict[str, float]:
    with LOCK, tempfile.TemporaryDirectory() as d:
        f = Path(d) / "m.inp"
        f.write_text(inp_text(rain, tide_cd, dict(blocks)), encoding="utf-8")
        with Simulation(str(f)) as sim:
            for _ in sim:
                pass
            return {
                n.nodeid: n.statistics["flooding_volume"]
                for n in Nodes(sim)
                if n.nodeid != "SEA"
            }


def run(rain: int, tide_cd: float, blocks: dict[str, int]) -> dict[str, float]:
    return dict(_run(rain, tide_cd, tuple(sorted(blocks.items()))))


def severity(m3: float) -> str:
    return "Severe" if m3 > 500 else "High" if m3 > 150 else "Moderate" if m3 > 20 else "Low"


def simulate(rain: int, tide: float, blockage: int) -> dict:
    meta, _, pipes, _, silted = load_area()
    blocks = {p: blockage for p in silted}
    flood = run(rain, tide, blocks)
    total = sum(flood.values())

    without = {
        "Blocked drains": run(rain, tide, {}),
        "High tide": run(rain, 0.0, blocks),
        "Heavy rainfall": run(min(rain, 25), tide, blocks),
    }

    roads = []
    for pid, p in pipes.items():
        u, v = p["u"], p["v"]
        worst = max((u, v), key=lambda n: flood[n])
        vol = flood[worst]
        drop = {k: vol - w[worst] for k, w in without.items()}
        cause = max(drop, key=drop.get)
        if drop[cause] <= 1:
            cause = "Drain capacity"
        coords = p["coords"]
        mid = coords[len(coords) // 2]
        roads.append({
            "id": pid,
            "name": p["name"],
            "highway": p["highway"],
            "coords": coords,       # [[lon, lat], ...] for MapLibre GeoJSON
            "center": mid,          # [lon, lat] for flyTo
            "volume": round(vol),
            "severity": severity(vol),
            "cause": cause if vol > 20 else None,
        })

    priority = []
    for pid in silted:
        if blockage:
            saved = total - sum(
                run(rain, tide, {k: val for k, val in blocks.items() if k != pid}).values()
            )
            priority.append({
                "drain": pid,
                "name": pipes[pid]["name"],
                "saved": round(saved),
            })
    priority.sort(key=lambda x: -x["saved"])

    return {
        "total": round(total),
        "roads": roads,
        "priority": priority,
        "meta": {
            "area_name": meta["area_name"],
            "center": meta["center"],
            "elevation_source": meta["elevation_source"],
            "elevation_datum": meta["elevation_datum"],
            "tide_datum": meta["tide_datum"],
            "tide_msl_m": round(tide + c.CD_TO_MSL_OFFSET_M, 2),
            "cd_to_msl_offset_m": c.CD_TO_MSL_OFFSET_M,
        },
    }
