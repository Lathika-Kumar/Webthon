"""Forecast mode: fetches 3-hour rainfall from Open-Meteo (or falls back to
invented sample_forecast.json) and runs a time-varying PySWMM simulation with
a drain-out period after the rain ends.
"""
import json
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from pyswmm import Simulation, Nodes
import config as c
import model

SAMPLE_FILE = Path(__file__).parent / "data" / "sample_forecast.json"
RAIN_STEPS = 12          # 12 x 15 min = 3 hours of rainfall
STEP_MINUTES = 15
DRAIN_HOURS = 2          # extra time after rain ends for water to drain
TOTAL_STEPS = RAIN_STEPS + (DRAIN_HOURS * 60) // STEP_MINUTES  # 20 frames (5 hours)


def load_sample_forecast() -> dict:
    """Load the clearly labelled invented sample monsoon forecast JSON."""
    raw = json.loads(SAMPLE_FILE.read_text(encoding="utf-8"))
    return {
        "source": "sample",
        "label": raw.get("label", "Sample monsoon forecast (invented sample data)"),
        "note": raw.get("note", "Invented sample data."),
        "step_minutes": int(raw.get("step_minutes", STEP_MINUTES)),
        "times": list(raw["times"]),
        "rain_mm_h": [float(v) for v in raw["rain_mm_h"]],
        "used_fallback": False,
        "fallback_reason": None,
    }


def _format_step_times(start_hhmm: str, count: int, step_minutes: int) -> list[str]:
    base = datetime.strptime(start_hhmm, "%H:%M")
    return [(base + timedelta(minutes=i * step_minutes)).strftime("%H:%M") for i in range(count)]


def parse_open_meteo(payload: dict) -> dict:
    """Parse Open-Meteo JSON (minutely_15 preferred, hourly fallback) into 12 x 15-min mm/h steps."""
    m15 = payload.get("minutely_15")
    if m15 and m15.get("precipitation") and m15.get("time"):
        precips = list(m15["precipitation"])[:RAIN_STEPS]
        raw_times = list(m15["time"])[:RAIN_STEPS]
        if len(precips) >= 1 and all(p is not None for p in precips):
            # Open-Meteo minutely_15 precipitation is mm per 15-min interval -> multiply by 4 for mm/h
            rain_mm_h = [round(max(0.0, float(p) * 4.0), 1) for p in precips]
            times = [str(t).split("T")[-1][:5] for t in raw_times]
            while len(rain_mm_h) < RAIN_STEPS:
                rain_mm_h.append(0.0)
                times = _format_step_times(times[0], RAIN_STEPS, STEP_MINUTES)
            return {
                "source": "open_meteo",
                "label": "Open-Meteo 15-min forecast (modeled)",
                "note": "Forecast-based rainfall from Open-Meteo (mm/15 min converted to mm/h).",
                "step_minutes": STEP_MINUTES,
                "times": times,
                "rain_mm_h": rain_mm_h,
                "used_fallback": False,
                "fallback_reason": None,
            }

    hourly = payload.get("hourly")
    if hourly and hourly.get("precipitation") and hourly.get("time"):
        precips = list(hourly["precipitation"])[:3]
        raw_times = list(hourly["time"])[:3]
        if len(precips) >= 1 and all(p is not None for p in precips):
            start_hhmm = str(raw_times[0]).split("T")[-1][:5]
            rain_mm_h = []
            for p in precips:
                val = round(max(0.0, float(p)), 1)
                rain_mm_h.extend([val] * 4)
            rain_mm_h = (rain_mm_h + [0.0] * RAIN_STEPS)[:RAIN_STEPS]
            times = _format_step_times(start_hhmm, RAIN_STEPS, STEP_MINUTES)
            return {
                "source": "open_meteo",
                "label": "Open-Meteo hourly forecast (modeled)",
                "note": "Forecast-based rainfall from Open-Meteo hourly values.",
                "step_minutes": STEP_MINUTES,
                "times": times,
                "rain_mm_h": rain_mm_h,
                "used_fallback": False,
                "fallback_reason": None,
            }

    raise ValueError("Open-Meteo response did not contain usable precipitation data.")


def fetch_open_meteo(lat: float, lon: float, timeout_s: float = 5.0) -> dict:
    """Fetch next 3 hours of rainfall for Hindmata from Open-Meteo."""
    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat:.6f}&longitude={lon:.6f}"
        f"&minutely_15=precipitation&forecast_minutely_15={RAIN_STEPS}"
        f"&hourly=precipitation&forecast_hours=3"
        f"&timezone=Asia%2FKolkata"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "FloodTwinAI/1.0"})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return parse_open_meteo(payload)


def get_rainfall_forecast(use_sample: bool = False) -> dict:
    """Get Open-Meteo rainfall or fall back cleanly to the invented sample JSON."""
    if use_sample:
        return load_sample_forecast()
    meta, _, _, _ = model.load_area()
    lat, lon = meta["center"]
    try:
        return fetch_open_meteo(lat, lon)
    except Exception as exc:
        fb = load_sample_forecast()
        fb["used_fallback"] = True
        fb["fallback_reason"] = f"Live Open-Meteo request failed ({type(exc).__name__}); showing invented sample monsoon forecast instead."
        return fb


def forecast_inp_text(rain_mm_h: list[float], tide_cd: float, blocks: dict[str, int], step_minutes: int = STEP_MINUTES) -> str:
    """Build a SWMM input file with time-varying rainfall plus drain-out tail."""
    meta, nodes, pipes, outfall = model.load_area()
    outfall_diam = meta["outfall_diam_m"]
    tide_msl = tide_cd + c.CD_TO_MSL_OFFSET_M
    rain_hours = (len(rain_mm_h) * step_minutes) / 60.0
    end_hours = int(round(rain_hours + c.DRAIN_HOURS))

    ts_lines = []
    for i, val in enumerate(rain_mm_h):
        mins = i * step_minutes
        ts_lines.append(f"T {mins // 60}:{mins % 60:02d} {float(val):.2f}")
    end_rain_mins = len(rain_mm_h) * step_minutes
    ts_lines.append(f"T {end_rain_mins // 60}:{end_rain_mins % 60:02d} 0")

    L = [
        "[OPTIONS]",
        "FLOW_UNITS CMS",
        "INFILTRATION HORTON",
        "FLOW_ROUTING DYNWAVE",
        "START_DATE 01/01/2026",
        "START_TIME 00:00:00",
        "END_DATE 01/01/2026",
        f"END_TIME {end_hours:02d}:00:00",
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
        f"SEA {c.SEA_OUTFALL_INVERT_M:.2f} FIXED {tide_msl:.2f} NO",
        "[CONDUITS]",
    ]
    for pid, p in pipes.items():
        u, v = p["u"], p["v"]
        inv_u = nodes[u]["ground"] - c.DRAIN_DEPTH_M
        inv_v = nodes[v]["ground"] - c.DRAIN_DEPTH_M
        inlet_off = max(0.0, round(inv_v - inv_u, 2))
        L.append(f"{pid} {u} {v} {p['length_m']:.1f} {c.MANNING_N} {inlet_off:.2f} 0")
    L += [f"OUT {outfall} SEA {c.OUTFALL_LENGTH_M:.1f} {c.MANNING_N} 0 0", "[XSECTIONS]"]
    for pid, p in pipes.items():
        d_eff = p["diam"] * (1 - 0.8 * blocks.get(pid, 0) / 100)
        L.append(f"{pid} CIRCULAR {d_eff:.3f} 0 0 0 1")
    L.append(f"OUT CIRCULAR {outfall_diam:.3f} 0 0 0 1")
    return "\n".join(L) + "\n"


def simulate_forecast(rain_data: dict, tide_cd: float, blockage: int) -> dict:
    """Run SWMM with time-varying rainfall and record per-interval flooding frames."""
    meta, nodes, pipes, _ = model.load_area()
    step_minutes = int(rain_data.get("step_minutes", STEP_MINUTES))
    rain_series = [float(v) for v in rain_data["rain_mm_h"]]
    times_rain = list(rain_data["times"])
    total_frames = len(rain_series) + (DRAIN_HOURS * 60) // step_minutes

    # Extend timestamps into the drain-out period
    if len(times_rain) < total_frames:
        all_times = _format_step_times(times_rain[0], total_frames, step_minutes)
    else:
        all_times = times_rain[:total_frames]
    all_rain = rain_series + [0.0] * (total_frames - len(rain_series))

    blocks = {pid: blockage for pid in pipes} if blockage > 0 else {}
    inp = forecast_inp_text(rain_series, tide_cd, blocks, step_minutes)

    with model.LOCK:
        model.SWMM_TMP_DIR.mkdir(parents=True, exist_ok=True)
        f = model.SWMM_TMP_DIR / "forecast.inp"
        f.write_text(inp, encoding="utf-8")

        frames_node_vol: list[dict[str, float]] = []
        prev_cum = {nid: 0.0 for nid in nodes}
        start_dt = datetime(2026, 1, 1, 0, 0, 0)
        next_sample_idx = 1

        with Simulation(str(f)) as sim:
            swmm_nodes = [n for n in Nodes(sim) if n.nodeid != "SEA"]
            for _ in sim:
                elapsed_min = (sim.current_time - start_dt).total_seconds() / 60.0
                while next_sample_idx <= total_frames and elapsed_min >= next_sample_idx * step_minutes - 1e-6:
                    interval = {}
                    for n in swmm_nodes:
                        cum = float(n.statistics["flooding_volume"])
                        interval[n.nodeid] = max(0.0, cum - prev_cum[n.nodeid])
                        prev_cum[n.nodeid] = cum
                    frames_node_vol.append(interval)
                    next_sample_idx += 1

            # Capture final state if loop ended slightly before last sample
            while len(frames_node_vol) < total_frames:
                interval = {}
                for n in swmm_nodes:
                    cum = float(n.statistics["flooding_volume"])
                    interval[n.nodeid] = max(0.0, cum - prev_cum[n.nodeid])
                    prev_cum[n.nodeid] = cum
                frames_node_vol.append(interval)

        rpt = (model.SWMM_TMP_DIR / "forecast.rpt").read_text(encoding="utf-8", errors="ignore")
        continuity = model._parse_continuity(rpt)

    frames = []
    running_cum = 0.0
    for idx in range(total_frames):
        nv = frames_node_vol[idx]
        frame_total = sum(nv.values())
        running_cum += frame_total
        road_vols = model._allocate_road_volumes(nv, pipes)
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
                "severity": model.severity(vol, p["length_m"]),
            })
        frames.append({
            "index": idx,
            "time": all_times[idx],
            "rain_mm_h": round(all_rain[idx], 1),
            "is_drain_tail": idx >= len(rain_series),
            "total_m3": round(frame_total),
            "cumulative_m3": round(running_cum),
            "roads": roads,
        })

    peak_frame = max(frames, key=lambda fr: fr["total_m3"])
    peak = {
        "index": peak_frame["index"],
        "time": peak_frame["time"],
        "total_m3": peak_frame["total_m3"],
    }

    return {
        "source": rain_data["source"],
        "label": rain_data["label"],
        "note": rain_data.get("note", ""),
        "used_fallback": bool(rain_data.get("used_fallback", False)),
        "fallback_reason": rain_data.get("fallback_reason"),
        "step_minutes": step_minutes,
        "rain_hours": round((len(rain_series) * step_minutes) / 60.0, 2),
        "drain_hours": DRAIN_HOURS,
        "total_m3": round(running_cum),
        "peak": peak,
        "frames": frames,
        "meta": {
            "area_name": meta["area_name"],
            "center": meta["center"],
            "elevation_source": meta["elevation_source"],
            "elevation_datum": meta["elevation_datum"],
            "tide_datum": meta["tide_datum"],
            "tide_msl_m": round(tide_cd + c.CD_TO_MSL_OFFSET_M, 2),
            "cd_to_msl_offset_m": c.CD_TO_MSL_OFFSET_M,
            "design_rainfall_mm_h": c.DESIGN_RAINFALL_MM_H,
            "outfall_diam_m": meta["outfall_diam_m"],
            "continuity_error": continuity,
        },
    }


def run_forecast(tide_cd: float, blockage: int, use_sample: bool = False) -> dict:
    rain_data = get_rainfall_forecast(use_sample=use_sample)
    return simulate_forecast(rain_data, tide_cd, blockage)
