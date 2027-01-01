"""Builds a SWMM input file from saved Hindmata road/elevation data, runs it and explains the result."""
import json
import math
import re
import tempfile
import threading
from functools import lru_cache
from pathlib import Path
from pyswmm import Simulation, Nodes
import config as c

LOCK = threading.Lock()  # SWMM allows one simulation at a time per process
DATA_FILE = Path(__file__).parent / "data" / "area.geojson"
SURROGATE_FILE = Path(__file__).parent / "data" / "surrogate.joblib"
SWMM_TMP_DIR = Path(tempfile.gettempdir()) / "floodtwin_swmm"


@lru_cache(maxsize=1)
def load_surrogate():
    """Load trained Random Forest surrogate if present; returns None if missing."""
    if not SURROGATE_FILE.exists():
        return None
    import joblib
    return joblib.load(SURROGATE_FILE)


def _manning_diameter(area_ha: float, slope: float) -> float:
    """Size circular pipe using Rational Method (Q = C*i*A) + Manning's full-flow equation."""
    if area_ha <= 0:
        return c.MIN_PIPE_DIAMETER_M
    i_m_s = c.DESIGN_RAINFALL_MM_H / 3_600_000.0
    a_m2 = area_ha * 10_000.0
    q_cms = c.RUNOFF_COEFF * i_m_s * a_m2
    s = max(c.ASSUMED_SLOPE_M_PER_M, float(slope))
    d_raw = ((q_cms * c.MANNING_N * (4.0 ** (5.0 / 3.0))) / (math.pi * (s ** 0.5))) ** (3.0 / 8.0)
    d_rounded = math.ceil(d_raw / c.PIPE_SIZE_STEP_M) * c.PIPE_SIZE_STEP_M
    return round(max(c.MIN_PIPE_DIAMETER_M, d_rounded), 2)


def _size_network(nodes: dict, pipes: dict, outfall: str) -> float:
    """Accumulate upstream catchment area down the downhill DAG and size every pipe + outfall."""
    out_edges = {n: [] for n in nodes}
    for pid, p in pipes.items():
        out_edges[p["u"]].append(pid)

    area = {n: c.CATCHMENT_HA for n in nodes}
    # Process nodes from farthest from outfall down to outfall (guaranteed acyclic by dist)
    order = sorted(nodes.keys(), key=lambda n: (nodes[n]["dist"], nodes[n]["ground"]), reverse=True)
    for n in order:
        outs = out_edges[n]
        if not outs:
            continue
        share = area[n] / len(outs)
        for pid in outs:
            p = pipes[pid]
            p["upstream_area_ha"] = round(share, 2)
            slope = (nodes[p["u"]]["ground"] - nodes[p["v"]]["ground"]) / max(p["length_m"], 1.0)
            p["diam"] = _manning_diameter(share, slope)
            area[p["v"]] += share

    total_area_ha = sum(c.CATCHMENT_HA for _ in nodes)
    # Size outfall for total contributing area at design grade
    outfall_diam = _manning_diameter(total_area_ha, c.ASSUMED_SLOPE_M_PER_M)
    return outfall_diam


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
            nodes[p["id"]] = {
                "ground": float(p["ground_m"]),
                "dist": float(p.get("dist_outfall_m", 0.0)),
                "pos": [lat, lon],
            }
        elif p["feature_type"] == "road":
            pipes[p["id"]] = {
                "u": p["u"],
                "v": p["v"],
                "name": p["name"],
                "highway": p["highway"],
                "length_m": float(p["length_m"]),
                "diam": c.MIN_PIPE_DIAMETER_M,
                "upstream_area_ha": c.CATCHMENT_HA,
                "coords": feat["geometry"]["coordinates"],  # [[lon, lat], ...]
            }
    # Orient every pipe toward the outfall (decreasing network distance) to eliminate pits
    # while keeping real DEM ground elevations intact. Non-negative conduit slopes are
    # enforced in inp_text() via inlet_off.
    for pid, p in pipes.items():
        u, v = p["u"], p["v"]
        if (nodes[u]["dist"], nodes[u]["ground"]) < (nodes[v]["dist"], nodes[v]["ground"]):
            p["u"], p["v"] = v, u
            p["coords"] = list(reversed(p["coords"]))
    # Label unnamed roads as "Lane near <closest named road>"
    named = [
        (p["name"], p["coords"][len(p["coords"]) // 2])
        for p in pipes.values()
        if p["name"] != "Unnamed Road"
    ]
    if named:
        for p in pipes.values():
            if p["name"] == "Unnamed Road":
                mx, my = p["coords"][len(p["coords"]) // 2]
                closest_name = min(named, key=lambda item: (item[1][0] - mx) ** 2 + (item[1][1] - my) ** 2)[0]
                p["name"] = f"Lane near {closest_name}"
    outfall = meta["outfall_node"]
    meta["outfall_diam_m"] = _size_network(nodes, pipes, outfall)
    return meta, nodes, pipes, outfall


def build_swmm_inp(
    rain_series: list[float],
    tide_cd_series: float | list[float],
    blocks: dict[str, int],
    step_minutes: int = 15,
    drain_hours: int = 0,
) -> str:
    """Shared SWMM .inp builder supporting constant or time-varying rainfall & tide.

    Preserves unrounded float precision for rainfall intensity (mm/h) and tide (m CD).
    Handles simulations longer than 24 hours by incrementing END_DATE properly.
    """
    from datetime import datetime, timedelta

    meta, nodes, pipes, outfall = load_area()
    outfall_diam = meta["outfall_diam_m"]
    total_rain_mins = len(rain_series) * step_minutes
    total_mins = total_rain_mins + drain_hours * 60
    start_dt = datetime(2026, 1, 1, 0, 0, 0)
    end_dt = start_dt + timedelta(minutes=total_mins)

    ts_lines: list[str] = []
    for i, val in enumerate(rain_series):
        mins = i * step_minutes
        ts_lines.append(f"T {mins // 60}:{mins % 60:02d} {float(val):.4f}")
    ts_lines.append(f"T {total_rain_mins // 60}:{total_rain_mins % 60:02d} 0")

    is_tide_series = isinstance(tide_cd_series, list) and len(tide_cd_series) > 0
    if is_tide_series:
        tide_vals = [float(v) + c.CD_TO_MSL_OFFSET_M for v in tide_cd_series]
        # Only use TIMESERIES if values actually vary; otherwise FIXED is cleaner & faster
        if max(tide_vals) - min(tide_vals) > 1e-4:
            for i, msl in enumerate(tide_vals):
                mins = i * step_minutes
                ts_lines.append(f"TIDE_TS {mins // 60}:{mins % 60:02d} {msl:.4f}")
            outfall_line = f"SEA {c.SEA_OUTFALL_INVERT_M:.2f} TIMESERIES TIDE_TS NO"
        else:
            outfall_line = f"SEA {c.SEA_OUTFALL_INVERT_M:.2f} FIXED {tide_vals[0]:.4f} NO"
    else:
        const_tide_cd = float(tide_cd_series[0] if isinstance(tide_cd_series, list) else tide_cd_series)
        tide_msl = const_tide_cd + c.CD_TO_MSL_OFFSET_M
        outfall_line = f"SEA {c.SEA_OUTFALL_INVERT_M:.2f} FIXED {tide_msl:.2f} NO"

    L = [
        "[OPTIONS]",
        "FLOW_UNITS CMS",
        "INFILTRATION HORTON",
        "FLOW_ROUTING DYNWAVE",
        f"START_DATE {start_dt.strftime('%m/%d/%Y')}",
        f"START_TIME {start_dt.strftime('%H:%M:%S')}",
        f"END_DATE {end_dt.strftime('%m/%d/%Y')}",
        f"END_TIME {end_dt.strftime('%H:%M:%S')}",
        f"REPORT_STEP 00:{step_minutes:02d}:00",
        "WET_STEP 00:01:00",
        "DRY_STEP 00:05:00",
        "ROUTING_STEP 15",
        "ALLOW_PONDING NO",
        "[RAINGAGES]",
        f"G INTENSITY 0:{step_minutes:02d} 1.0 TIMESERIES T",
        "[TIMESERIES]",
        *ts_lines,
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
        outfall_line,
        "[CONDUITS]",
    ]
    for pid, p in pipes.items():
        u, v = p["u"], p["v"]
        inv_u = nodes[u]["ground"] - c.DRAIN_DEPTH_M
        inv_v = nodes[v]["ground"] - c.DRAIN_DEPTH_M
        # Keep conduit slope non-negative even if raw DEM has local bumps
        inlet_off = max(0.0, round(inv_v - inv_u, 2))
        L.append(f"{pid} {u} {v} {p['length_m']:.1f} {c.MANNING_N} {inlet_off:.2f} 0")
    L += [f"OUT {outfall} SEA {c.OUTFALL_LENGTH_M:.1f} {c.MANNING_N} 0 0", "[XSECTIONS]"]
    for pid, p in pipes.items():
        d_eff = p["diam"] * (1 - 0.8 * blocks.get(pid, 0) / 100)
        L.append(f"{pid} CIRCULAR {d_eff:.3f} 0 0 0 1")
    L.append(f"OUT CIRCULAR {outfall_diam:.3f} 0 0 0 1")
    return "\n".join(L) + "\n"


def inp_text(rain: int, tide_cd: float, blocks: dict[str, int]) -> str:
    step_min = 15
    n_steps = (c.STORM_HOURS * 60) // step_min
    return build_swmm_inp(
        rain_series=[float(rain)] * n_steps,
        tide_cd_series=float(tide_cd),
        blocks=blocks,
        step_minutes=step_min,
        drain_hours=c.DRAIN_HOURS,
    )


def _parse_continuity(rpt_text: str) -> dict[str, float]:
    errs = re.findall(r"Continuity Error \(%\)\s+\.+\s+(-?\d+\.\d+)", rpt_text)
    return {
        "runoff_pct": float(errs[0]) if len(errs) >= 1 else 0.0,
        "routing_pct": float(errs[1]) if len(errs) >= 2 else 0.0,
    }


@lru_cache(maxsize=1024)
def _run(rain: int, tide_cd: float, blocks: tuple[tuple[str, int], ...]) -> tuple[dict[str, float], dict[str, float]]:
    with LOCK:
        with tempfile.TemporaryDirectory(prefix="floodtwin_swmm_") as tmp:
            tmp_dir = Path(tmp)
            f = tmp_dir / "m.inp"
            f.write_text(inp_text(rain, tide_cd, dict(blocks)), encoding="utf-8")
            with Simulation(str(f)) as sim:
                for _ in sim:
                    pass
                flood = {
                    n.nodeid: n.statistics["flooding_volume"]
                    for n in Nodes(sim)
                    if n.nodeid != "SEA"
                }
            rpt = (tmp_dir / "m.rpt").read_text(encoding="utf-8", errors="ignore")
            return flood, _parse_continuity(rpt)


def run(rain: int, tide_cd: float, blocks: dict[str, int]) -> dict[str, float]:
    flood, _ = _run(rain, tide_cd, tuple(sorted(blocks.items())))
    return dict(flood)


def severity(m3: float, length_m: float = 100.0) -> str:
    """Classify relative modeled risk level normalized by road length (thresholds unchanged)."""
    per_m = m3 / max(float(length_m), 1.0)
    if per_m >= c.SEV_SEVERE_M3_PER_M:
        return "Severe"
    if per_m >= c.SEV_HIGH_M3_PER_M:
        return "High"
    if per_m >= c.SEV_MODERATE_M3_PER_M:
        return "Moderate"
    return "Low"


def _allocate_road_volumes(flood: dict[str, float], pipes: dict) -> dict[str, float]:
    """Split each junction's flood volume among its connected roads proportionally by length.
    Guarantees sum(road_volumes) == sum(junction_flood_volumes) with no double counting.
    """
    node_len: dict[str, float] = {}
    for p in pipes.values():
        ln = max(float(p["length_m"]), 1.0)
        node_len[p["u"]] = node_len.get(p["u"], 0.0) + ln
        node_len[p["v"]] = node_len.get(p["v"], 0.0) + ln
    road_vols: dict[str, float] = {}
    for pid, p in pipes.items():
        ln = max(float(p["length_m"]), 1.0)
        u, v = p["u"], p["v"]
        share_u = flood.get(u, 0.0) * (ln / node_len[u])
        share_v = flood.get(v, 0.0) * (ln / node_len[v])
        road_vols[pid] = share_u + share_v
    return road_vols


@lru_cache(maxsize=256)
def simulate(rain: int, tide: float, blockage: int, clean: str | None = None) -> dict:
    meta, _, pipes, _ = load_area()
    clean_id = clean if clean in pipes else None
    blocks = {pid: blockage for pid in pipes if pid != clean_id} if blockage > 0 else {}
    flood, continuity = _run(rain, tide, tuple(sorted(blocks.items())))
    total = sum(flood.values())

    without = {
        "Blocked drains": run(rain, tide, {}),
        "High tide": run(rain, 0.0, blocks),
        "Heavy rainfall": run(min(rain, 25), tide, blocks),
    }
    road_vols = _allocate_road_volumes(flood, pipes)
    without_vols = {k: _allocate_road_volumes(w, pipes) for k, w in without.items()}

    roads = []
    for pid, p in pipes.items():
        vol = road_vols[pid]
        drop = {k: vol - wv[pid] for k, wv in without_vols.items()}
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
            "length_m": p["length_m"],
            "diam_m": p["diam"],
            "volume": round(vol),
            "m3_per_m": round(vol / max(p["length_m"], 1.0), 2),
            "severity": severity(vol, p["length_m"]),
            "cause": cause if vol > 20 else None,
            "what_if": {
                "clear_drains_drop": round(drop["Blocked drains"]),
                "zero_tide_drop": round(drop["High tide"]),
                "rain_25_drop": round(drop["Heavy rainfall"]),
            },
        })

    priority = []
    repair_ranking = []
    worsened = []
    if blockage > 0:
        all_effects = []
        for pid in pipes:
            if pid == clean_id:
                continue
            cleaned = {k: val for k, val in blocks.items() if k != pid}
            saved = total - sum(run(rain, tide, cleaned).values())
            length_m = float(pipes[pid]["length_m"])
            assumed_cost_inr = max(1, round(length_m * c.ASSUMED_DESILTING_COST_INR_PER_M))
            m3_per_1000_inr = round((saved / assumed_cost_inr) * 1000.0, 2)
            all_effects.append({
                "drain": pid,
                "name": pipes[pid]["name"],
                "length_m": round(length_m, 1),
                "saved": round(saved),
                "assumed_cost_inr": assumed_cost_inr,
                "m3_per_1000_inr": m3_per_1000_inr,
                "cost_status": "assumed",
            })
        positives = [x for x in all_effects if x["saved"] > 0]
        priority = sorted(positives, key=lambda x: -x["saved"])[:5]
        repair_ranking = sorted(positives, key=lambda x: -x["m3_per_1000_inr"])[:5]
        worsened = sorted([x for x in all_effects if x["saved"] < 0], key=lambda x: x["saved"])[:5]

    avoided_clear_drains = round(total - sum(without["Blocked drains"].values()))

    return {
        "total": round(total),
        "avoided_clear_drains": avoided_clear_drains,
        "cleaned": clean_id,
        "roads": roads,
        "priority": priority,
        "repair_ranking": repair_ranking,
        "worsened": worsened,
        "meta": {
            "area_name": meta["area_name"],
            "center": meta["center"],
            "elevation_source": meta["elevation_source"],
            "elevation_datum": meta["elevation_datum"],
            "tide_datum": meta["tide_datum"],
            "tide_msl_m": round(tide + c.CD_TO_MSL_OFFSET_M, 2),
            "cd_to_msl_offset_m": c.CD_TO_MSL_OFFSET_M,
            "design_rainfall_mm_h": c.DESIGN_RAINFALL_MM_H,
            "outfall_diam_m": meta["outfall_diam_m"],
            "continuity_error": continuity,
        },
    }


def predict_fast(rain: int, tide: float, blockage: int) -> dict:
    """Fast Random Forest surrogate prediction. Returns {available: False} if model file is missing.
    When rain is low (<= 25 mm/h), confirms against SWMM and returns 0 only if SWMM confirms 0.
    """
    bundle = load_surrogate()
    if bundle is None:
        return {"available": False}
    _, _, pipes, _ = load_area()
    zero_confirmed = False
    if rain <= 25:
        blocks = {pid: blockage for pid in pipes} if blockage > 0 else {}
        swmm_flood = run(rain, tide, blocks)
        if sum(swmm_flood.values()) == 0:
            flood = {nid: 0.0 for nid in bundle["node_ids"]}
            zero_confirmed = True
        else:
            preds = bundle["model"].predict([[rain, tide, blockage]])[0]
            flood = {nid: max(0.0, float(val)) for nid, val in zip(bundle["node_ids"], preds)}
    else:
        preds = bundle["model"].predict([[rain, tide, blockage]])[0]
        flood = {nid: max(0.0, float(val)) for nid, val in zip(bundle["node_ids"], preds)}
    total = sum(flood.values())
    road_vols = _allocate_road_volumes(flood, pipes)
    roads = []
    for pid, p in pipes.items():
        vol = road_vols[pid]
        coords = p["coords"]
        roads.append({
            "id": pid,
            "name": p["name"],
            "highway": p["highway"],
            "coords": coords,
            "center": coords[len(coords) // 2],
            "length_m": p["length_m"],
            "diam_m": p["diam"],
            "volume": round(vol),
            "m3_per_m": round(vol / max(p["length_m"], 1.0), 2),
            "severity": severity(vol, p["length_m"]),
        })
    return {
        "available": True,
        "source": "ai_estimate",
        "zero_confirmed_by_swmm": zero_confirmed,
        "total": round(total),
        "roads": roads,
    }


@lru_cache(maxsize=128)
def cleaning_plan(rain: int, tide: float, blockage: int, max_drains: int = 3) -> dict:
    """Step-by-step greedy SWMM plan: pick the best drain, clear it, then pick the next best."""
    _, _, pipes, _ = load_area()
    blocks = {pid: blockage for pid in pipes} if blockage > 0 else {}
    before_flood, _ = _run(rain, tide, tuple(sorted(blocks.items())))
    before_total = sum(before_flood.values())
    current_total = before_total
    steps = []
    chosen = set()

    if blockage > 0:
        for step_num in range(1, max_drains + 1):
            best_pid = None
            best_saved = 0.0
            best_total = current_total
            for pid in pipes:
                if pid in chosen:
                    continue
                trial = {k: v for k, v in blocks.items() if k != pid}
                trial_total = sum(run(rain, tide, trial).values())
                saved = current_total - trial_total
                if saved > best_saved:
                    best_saved = saved
                    best_pid = pid
                    best_total = trial_total
            if best_pid is None or round(best_saved) <= 0:
                break
            chosen.add(best_pid)
            blocks.pop(best_pid, None)
            current_total = best_total
            coords = pipes[best_pid]["coords"]
            steps.append({
                "step": step_num,
                "drain": best_pid,
                "name": pipes[best_pid]["name"],
                "saved": round(best_saved),
                "after_total": round(current_total),
                "center": coords[len(coords) // 2],
            })

    final_flood = run(rain, tide, blocks)
    road_vols = _allocate_road_volumes(final_flood, pipes)
    roads = []
    for pid, p in pipes.items():
        vol = road_vols[pid]
        coords = p["coords"]
        roads.append({
            "id": pid,
            "name": p["name"],
            "highway": p["highway"],
            "coords": coords,
            "center": coords[len(coords) // 2],
            "length_m": p["length_m"],
            "diam_m": p["diam"],
            "volume": round(vol),
            "m3_per_m": round(vol / max(p["length_m"], 1.0), 2),
            "severity": severity(vol, p["length_m"]),
        })

    return {
        "before_total": round(before_total),
        "after_total": round(current_total),
        "total_saved": round(before_total - current_total),
        "steps": steps,
        "roads": roads,
    }


@lru_cache(maxsize=1)
def compare_scenarios() -> list[dict]:
    """Compare the 3 preset scenarios side by side using SWMM only."""
    presets = [
        ("Normal monsoon", 60, 2.0, 20),
        ("Cloudburst", 120, 2.0, 20),
        ("Blocked drains", 90, 2.0, 80),
    ]
    out = []
    for label, rain, tide, blockage in presets:
        res = simulate(rain, tide, blockage)
        high = sum(1 for r in res["roads"] if r["severity"] == "High")
        severe = sum(1 for r in res["roads"] if r["severity"] == "Severe")
        top = res["priority"][0] if res["priority"] else None
        out.append({
            "label": label,
            "rain": rain,
            "tide": tide,
            "blockage": blockage,
            "total": res["total"],
            "high_roads": high,
            "severe_roads": severe,
            "top_drain": top,
        })
    return out
