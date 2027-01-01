"""Forecast mode: retrieves upcoming 3-hour rainfall from Open-Meteo (via weather.py),
runs a continuous time-varying PySWMM simulation with optional historical warm-up and
2-hour assumed zero-rain drainage recovery tail.

Never automatically switches to invented sample data when Open-Meteo fails.
The invented sample_forecast.json is served ONLY when explicitly requested (use_sample=True).
"""
from __future__ import annotations

import json
import tempfile
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from pyswmm import Nodes, Simulation

import config as c
import drains
import model
import tide as tide_svc
import weather

SAMPLE_FILE = Path(__file__).parent / "data" / "sample_forecast.json"
RAIN_STEPS = (c.FORECAST_HOURS * 60) // c.FORECAST_STEP_MINUTES  # 12 x 15 min = 3 hours
STEP_MINUTES = c.FORECAST_STEP_MINUTES
DRAIN_HOURS = c.DRAIN_HOURS  # 2 hours assumed drainage recovery
TOTAL_STEPS = RAIN_STEPS + (DRAIN_HOURS * 60) // STEP_MINUTES  # 20 frames (5 hours)
RECOVERY_LABEL = "Simulated drainage recovery assuming rainfall stops."

_SIM_CACHE_LOCK = threading.Lock()
_SIM_CACHE: dict[str, dict[str, Any]] = {}
_SIM_CACHE_MAX = 32


def clear_sim_cache() -> None:
    with _SIM_CACHE_LOCK:
        _SIM_CACHE.clear()


def load_sample_forecast() -> dict[str, Any]:
    raw = json.loads(SAMPLE_FILE.read_text(encoding="utf-8"))
    base_dt = weather.parse_iso_ist("2026-07-01T00:00:00+05:30")
    step_min = int(raw.get("step_minutes", STEP_MINUTES))
    rain_mm_h = [float(v) for v in raw["rain_mm_h"]]
    timestamps = [(base_dt + timedelta(minutes=i * step_min)).isoformat() for i in range(len(rain_mm_h))]
    times = [str(t) for t in raw["times"]]
    return {
        "status": "sample",
        "source": "sample",
        "label": "Demonstration using synthetic rainfall data.",
        "note": raw.get("note", "Synthetic sample monsoon rainfall profile for demonstration only."),
        "step_minutes": step_min,
        "times": times,
        "timestamps": timestamps,
        "rain_mm_h": rain_mm_h,
        "probabilities": [None] * len(rain_mm_h),
        "temporal_resolution": "synthetic_demo",
        "is_stale": False,
        "used_fallback": False,
        "fallback_reason": None,
        "warnings": ["Demonstration using synthetic rainfall data. Not measured or live forecast data."],
        "retrieved_at": weather.now_ist().isoformat(),
        "window_start": timestamps[0] if timestamps else None,
        "window_end": (base_dt + timedelta(minutes=len(rain_mm_h) * step_min)).isoformat() if timestamps else None,
        "history_intervals": [],
        "history_meta": {
            "status": "not_used",
            "interval_count": 0,
            "is_complete": False,
            "initialization_method": "dry_start_demo",
        },
        "cache_status": "synthetic",
    }


def _format_step_times(start_hhmm: str, count: int, step_minutes: int) -> list[str]:
    base = datetime.strptime(start_hhmm, "%H:%M")
    return [(base + timedelta(minutes=i * step_minutes)).strftime("%H:%M") for i in range(count)]


def parse_open_meteo(payload: dict[str, Any], reference_time: datetime | None = None) -> dict[str, Any]:
    meta, _, _, _ = model.load_area()
    lat, lon = meta["center"]
    parsed = weather.parse_open_meteo_payload(
        payload,
        requested_lat=float(lat),
        requested_lon=float(lon),
        reference_time=reference_time,
    )
    fc = parsed["forecast"]
    intervals = fc["intervals"]
    if not intervals:
        raise ValueError("Open-Meteo response did not contain valid future precipitation intervals.")
    return {
        "status": fc["status"],
        "source": "open_meteo",
        "label": (
            "Open-Meteo hourly-derived forecast (modeled)"
            if fc["temporal_resolution"] == "hourly_derived"
            else "Open-Meteo 15-min forecast (modeled)"
        ),
        "note": "Forecast-based rainfall from Open-Meteo (converted to mm/h).",
        "step_minutes": STEP_MINUTES,
        "times": [it["time_ist"] for it in intervals],
        "timestamps": [it["timestamp"] for it in intervals],
        "rain_mm_h": [float(it["intensity_mm_h"]) for it in intervals],
        "probabilities": [it.get("precipitation_probability_pct") for it in intervals],
        "temporal_resolution": fc["temporal_resolution"],
        "is_stale": False,
        "used_fallback": False,
        "fallback_reason": None,
        "warnings": parsed.get("warnings", []),
        "retrieved_at": parsed.get("retrieved_at"),
        "window_start": fc.get("window_start"),
        "window_end": fc.get("window_end"),
        "history_intervals": parsed["history"]["intervals"],
        "history_meta": {
            "status": parsed["history"]["status"],
            "interval_count": parsed["history"]["interval_count"],
            "expected_interval_count": parsed["history"]["expected_interval_count"],
            "is_complete": parsed["history"]["is_complete"],
            "total_precipitation_mm": parsed["history"]["total_precipitation_mm"],
            "temporal_resolution": parsed["history"]["temporal_resolution"],
            "initialization_method": (
                "continuous_swmm_history_warmup"
                if parsed["history"]["interval_count"] > 0
                else "dry_start_no_history"
            ),
        },
        "cache_status": parsed.get("cache_status", "fresh"),
    }


def get_rainfall_forecast(use_sample: bool = False, force_refresh: bool = False) -> dict[str, Any]:
    if use_sample:
        return load_sample_forecast()

    snap = weather.get_weather_snapshot(force_refresh=force_refresh)
    if snap["status"] == "unavailable":
        return {
            "status": "unavailable",
            "source": "unavailable",
            "label": "Weather forecast unavailable",
            "note": snap.get("last_error") or "Open-Meteo weather provider is currently unreachable and no cached snapshot is available.",
            "step_minutes": STEP_MINUTES,
            "times": [],
            "timestamps": [],
            "rain_mm_h": [],
            "probabilities": [],
            "temporal_resolution": None,
            "is_stale": True,
            "used_fallback": False,
            "fallback_reason": snap.get("last_error"),
            "warnings": snap.get("warnings", ["Weather data unavailable."]),
            "retrieved_at": None,
            "window_start": None,
            "window_end": None,
            "history_intervals": [],
            "history_meta": {
                "status": "unavailable",
                "interval_count": 0,
                "is_complete": False,
                "initialization_method": "none",
            },
            "cache_status": snap.get("cache_status", "miss"),
        }

    fc = snap["forecast"]
    intervals = fc["intervals"]
    if not intervals:
        return {
            "status": "unavailable",
            "source": "open_meteo",
            "label": "Open-Meteo returned no future rainfall intervals",
            "note": "No valid future forecast intervals were available.",
            "step_minutes": STEP_MINUTES,
            "times": [],
            "timestamps": [],
            "rain_mm_h": [],
            "probabilities": [],
            "temporal_resolution": fc.get("temporal_resolution"),
            "is_stale": bool(snap.get("is_stale")),
            "used_fallback": snap.get("cache_status") == "stale_fallback",
            "fallback_reason": snap.get("last_error"),
            "warnings": snap.get("warnings", []),
            "retrieved_at": snap.get("retrieved_at"),
            "window_start": None,
            "window_end": None,
            "history_intervals": snap["history"]["intervals"],
            "history_meta": {
                "status": snap["history"]["status"],
                "interval_count": snap["history"]["interval_count"],
                "is_complete": snap["history"]["is_complete"],
                "initialization_method": "none",
            },
            "cache_status": snap.get("cache_status"),
        }

    is_stale = bool(snap.get("is_stale"))
    hist = snap["history"]
    return {
        "status": "stale" if is_stale else fc["status"],
        "source": "open_meteo",
        "label": (
            "Open-Meteo hourly-derived forecast (modeled)"
            if fc["temporal_resolution"] == "hourly_derived"
            else "Open-Meteo 15-min forecast (modeled)"
        ),
        "note": "Forecast-based rainfall from Open-Meteo (model forecast, not direct rain-gauge observations).",
        "step_minutes": STEP_MINUTES,
        "times": [it["time_ist"] for it in intervals],
        "timestamps": [it["timestamp"] for it in intervals],
        "rain_mm_h": [float(it["intensity_mm_h"]) for it in intervals],
        "probabilities": [it.get("precipitation_probability_pct") for it in intervals],
        "temporal_resolution": fc["temporal_resolution"],
        "is_stale": is_stale,
        "used_fallback": snap.get("cache_status") == "stale_fallback",
        "fallback_reason": snap.get("last_error"),
        "warnings": snap.get("warnings", []),
        "retrieved_at": snap.get("retrieved_at"),
        "window_start": fc.get("window_start"),
        "window_end": fc.get("window_end"),
        "history_intervals": hist["intervals"],
        "history_meta": {
            "status": hist["status"],
            "interval_count": hist["interval_count"],
            "expected_interval_count": hist.get("expected_interval_count"),
            "is_complete": hist["is_complete"],
            "total_precipitation_mm": hist.get("total_precipitation_mm"),
            "temporal_resolution": hist.get("temporal_resolution"),
            "initialization_method": (
                "continuous_swmm_history_warmup"
                if hist["interval_count"] > 0
                else "dry_start_no_history"
            ),
        },
        "cache_status": snap.get("cache_status"),
    }


def forecast_inp_text(
    rain_mm_h: list[float],
    tide_cd: float | list[float],
    blocks: dict[str, int],
    step_minutes: int = STEP_MINUTES,
    drain_hours: int = DRAIN_HOURS,
) -> str:
    return model.build_swmm_inp(
        rain_series=rain_mm_h,
        tide_cd_series=tide_cd,
        blocks=blocks,
        step_minutes=step_minutes,
        drain_hours=drain_hours,
    )


def _run_swmm_timeseries(
    rain_series: list[float],
    tide_cd_series: float | list[float],
    blocks: dict[str, int],
    step_minutes: int,
    drain_hours: int = 0,
) -> tuple[list[dict[str, float]], list[dict[str, float]], dict[str, float]]:
    _, nodes, _, _ = model.load_area()
    total_frames = len(rain_series) + (drain_hours * 60) // step_minutes
    if total_frames == 0:
        return [], [], {"runoff_pct": 0.0, "routing_pct": 0.0}

    inp = model.build_swmm_inp(rain_series, tide_cd_series, blocks, step_minutes, drain_hours)
    start_dt = datetime(2026, 1, 1, 0, 0, 0)

    with model.LOCK:
        with tempfile.TemporaryDirectory(prefix="floodtwin_swmm_ts_") as tmp:
            tmp_dir = Path(tmp)
            inp_path = tmp_dir / "ts.inp"
            rpt_path = tmp_dir / "ts.rpt"
            inp_path.write_text(inp, encoding="utf-8")
            frames_node_vol: list[dict[str, float]] = []
            frames_node_rate: list[dict[str, float]] = []
            prev_cum = {nid: 0.0 for nid in nodes}
            next_sample_idx = 1

            with Simulation(str(inp_path)) as sim:
                swmm_nodes = [n for n in Nodes(sim) if n.nodeid != "SEA"]
                for _ in sim:
                    elapsed_min = (sim.current_time - start_dt).total_seconds() / 60.0
                    while next_sample_idx <= total_frames and elapsed_min >= next_sample_idx * step_minutes - 1e-6:
                        interval_vol: dict[str, float] = {}
                        interval_rate: dict[str, float] = {}
                        for n in swmm_nodes:
                            cum = float(n.statistics["flooding_volume"])
                            interval_vol[n.nodeid] = max(0.0, cum - prev_cum[n.nodeid])
                            interval_rate[n.nodeid] = max(0.0, float(n.flooding))
                            prev_cum[n.nodeid] = cum
                        frames_node_vol.append(interval_vol)
                        frames_node_rate.append(interval_rate)
                        next_sample_idx += 1

                while len(frames_node_vol) < total_frames:
                    interval_vol = {}
                    interval_rate = {}
                    for n in swmm_nodes:
                        cum = float(n.statistics["flooding_volume"])
                        interval_vol[n.nodeid] = max(0.0, cum - prev_cum[n.nodeid])
                        interval_rate[n.nodeid] = max(0.0, float(n.flooding))
                        prev_cum[n.nodeid] = cum
                    frames_node_vol.append(interval_vol)
                    frames_node_rate.append(interval_rate)

            rpt_text = rpt_path.read_text(encoding="utf-8", errors="ignore") if rpt_path.exists() else ""
            continuity = model._parse_continuity(rpt_text)

    return frames_node_vol, frames_node_rate, continuity


def build_frame(
    idx: int,
    time_label: str,
    timestamp: str | None,
    rain_mm_h: float,
    tide_cd_m: float,
    nv: dict[str, float],
    nr: dict[str, float],
    pipes: dict[str, Any],
    running_cum: float,
    phase: str,
    probability_pct: float | None = None,
) -> dict[str, Any]:
    frame_total = sum(nv.values())
    total_rate = sum(nr.values())
    overflow_junctions = sum(1 for v in nv.values() if v > 1e-3)
    road_vols = model._allocate_road_volumes(nv, pipes)
    roads = []
    affected_roads = 0
    for pid, p in pipes.items():
        vol = road_vols[pid]
        sev = model.severity(vol, p["length_m"])
        if sev != "Low":
            affected_roads += 1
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
            "severity": sev,
        })
    return {
        "index": idx,
        "time": time_label,
        "timestamp": timestamp,
        "phase": phase,
        "rain_mm_h": round(rain_mm_h, 2),
        "precipitation_probability_pct": probability_pct,
        "tide_cd_m": round(tide_cd_m, 2),
        "tide_msl_m": round(tide_cd_m + c.CD_TO_MSL_OFFSET_M, 2),
        "is_drain_tail": phase == "recovery",
        "total_m3": round(frame_total),
        "overflow_rate_m3_s": round(total_rate, 3),
        "overflowing_junctions": overflow_junctions,
        "affected_roads": affected_roads,
        "cumulative_m3": round(running_cum + frame_total),
        "roads": roads,
    }


def generate_street_alerts(
    frames: list[dict[str, Any]],
    source_label: str,
    is_assumed_drain: bool,
    is_assumed_tide: bool,
    mode: str = "forecast",
) -> list[dict[str, Any]]:
    sev_rank = {"Severe": 3, "High": 2, "Moderate": 1, "Low": 0}
    actions = {
        "Severe": "Urgent municipal review recommended.",
        "High": "Priority drainage inspection recommended.",
        "Moderate": "Monitoring advisory — review drainage conditions.",
        "Low": "Normal monitoring status.",
    }
    by_street: dict[str, dict[str, Any]] = {}
    for fr in frames:
        if fr.get("phase") == "history":
            continue
        for r in fr.get("roads", []):
            sev = r["severity"]
            if sev == "Low":
                continue
            name = r["name"]
            prev = by_street.get(name)
            ts_str = fr.get("time", "")
            end_dt = None
            if fr.get("timestamp"):
                try:
                    end_dt = (weather.parse_iso_ist(fr["timestamp"]) + timedelta(minutes=15)).strftime("%H:%M")
                except Exception:
                    end_dt = None
            window = f"{ts_str}–{end_dt}" if end_dt else ts_str
            if not prev:
                by_street[name] = {
                    "street": name,
                    "severity": sev,
                    "peak_volume_m3": r["volume"],
                    "m3_per_m": r["m3_per_m"],
                    "first_time": ts_str,
                    "peak_time": ts_str,
                    "last_time": end_dt or ts_str,
                    "window": window,
                    "center": r["center"],
                    "action": actions[sev],
                    "source": source_label,
                    "assumptions": (
                        "Assumed drain conditions" + (", assumed tide" if is_assumed_tide else "")
                        if is_assumed_drain
                        else ("Assumed tide" if is_assumed_tide else "Configured inputs")
                    ),
                    "message": (
                        f"{sev} modeled overflow risk near {name} between {ts_str} and {end_dt or ts_str}. {actions[sev]}"
                        if mode == "forecast"
                        else f"{sev} modeled overflow risk near {name} ({r['volume']:,} m³). {actions[sev]}"
                    ),
                }
            else:
                prev["last_time"] = end_dt or ts_str
                prev["window"] = f"{prev['first_time']}–{prev['last_time']}"
                if (
                    sev_rank[sev] > sev_rank[prev["severity"]]
                    or (sev_rank[sev] == sev_rank[prev["severity"]] and r["volume"] > prev["peak_volume_m3"])
                ):
                    prev["severity"] = sev
                    prev["peak_volume_m3"] = r["volume"]
                    prev["m3_per_m"] = r["m3_per_m"]
                    prev["peak_time"] = ts_str
                    prev["action"] = actions[sev]
                    prev["message"] = (
                        f"{sev} modeled overflow risk near {name} between {prev['first_time']} and {prev['last_time']}. {actions[sev]}"
                        if mode == "forecast"
                        else f"{sev} modeled overflow risk near {name} ({r['volume']:,} m³). {actions[sev]}"
                    )
    return sorted(
        by_street.values(),
        key=lambda a: (sev_rank[a["severity"]], a["peak_volume_m3"]),
        reverse=True,
    )


def simulate_forecast(
    rain_data: dict[str, Any],
    tide_cd: float | list[float],
    blockage: int | dict[str, int],
    tide_meta: dict[str, Any] | None = None,
    drain_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    meta, _, pipes, _ = model.load_area()
    step_minutes = int(rain_data.get("step_minutes", STEP_MINUTES))
    rain_series = [float(v) for v in rain_data.get("rain_mm_h", [])]
    times_rain = list(rain_data.get("times", []))
    timestamps_rain = list(rain_data.get("timestamps", []))
    probs_rain = list(rain_data.get("probabilities", [None] * len(rain_series)))
    history_intervals = list(rain_data.get("history_intervals", []))

    hist_rain = [float(it["intensity_mm_h"]) for it in history_intervals if it.get("intensity_mm_h") is not None]
    hist_len = len(hist_rain)
    tail_steps = (DRAIN_HOURS * 60) // step_minutes
    fc_total_frames = len(rain_series) + tail_steps

    if timestamps_rain and len(timestamps_rain) >= len(rain_series):
        last_dt = weather.parse_iso_ist(timestamps_rain[-1])
        all_fc_ts = timestamps_rain[:len(rain_series)] + [
            (last_dt + timedelta(minutes=(i + 1) * step_minutes)).isoformat()
            for i in range(tail_steps)
        ]
        all_fc_times = [weather.parse_iso_ist(t).strftime("%H:%M") for t in all_fc_ts]
    else:
        all_fc_times = _format_step_times(times_rain[0], fc_total_frames, step_minutes) if times_rain else []
        all_fc_ts = [None] * fc_total_frames

    all_fc_rain = rain_series + [0.0] * tail_steps
    all_fc_probs = (probs_rain + [None] * fc_total_frames)[:fc_total_frames]
    combined_rain = hist_rain + rain_series

    if isinstance(blockage, dict):
        blocks = {pid: int(blockage.get(pid, c.DEFAULT_BLOCKAGE_PCT)) for pid in pipes}
    else:
        blocks = {pid: int(blockage) for pid in pipes} if blockage > 0 else {}

    if isinstance(tide_cd, list):
        tide_series_combined = list(tide_cd)
        if len(tide_series_combined) < hist_len + fc_total_frames:
            pad_val = tide_series_combined[-1] if tide_series_combined else c.DEFAULT_ASSUMED_TIDE_CD_M
            tide_series_combined = tide_series_combined + [pad_val] * (hist_len + fc_total_frames - len(tide_series_combined))
        ref_tide_cd = float(tide_series_combined[hist_len] if hist_len < len(tide_series_combined) else tide_series_combined[0])
    else:
        ref_tide_cd = float(tide_cd)
        tide_series_combined = [ref_tide_cd] * (hist_len + fc_total_frames)

    cache_key = json.dumps({
        "r": [round(x, 4) for x in combined_rain],
        "t": [round(x, 3) for x in tide_series_combined],
        "b": sorted(blocks.items()),
        "s": step_minutes,
        "d": DRAIN_HOURS,
    })
    with _SIM_CACHE_LOCK:
        cached_raw = _SIM_CACHE.get(cache_key)
    if cached_raw is None:
        frames_nv, frames_nr, continuity = _run_swmm_timeseries(
            rain_series=combined_rain,
            tide_cd_series=tide_series_combined,
            blocks=blocks,
            step_minutes=step_minutes,
            drain_hours=DRAIN_HOURS,
        )
        with _SIM_CACHE_LOCK:
            if len(_SIM_CACHE) >= _SIM_CACHE_MAX:
                _SIM_CACHE.pop(next(iter(_SIM_CACHE)))
            _SIM_CACHE[cache_key] = {
                "nv": frames_nv,
                "nr": frames_nr,
                "continuity": continuity,
            }
    else:
        frames_nv = cached_raw["nv"]
        frames_nr = cached_raw["nr"]
        continuity = cached_raw["continuity"]

    history_frames = []
    hist_cum = 0.0
    for i in range(hist_len):
        it = history_intervals[i]
        fr = build_frame(
            idx=i,
            time_label=it.get("time_ist", ""),
            timestamp=it.get("timestamp"),
            rain_mm_h=hist_rain[i],
            tide_cd_m=tide_series_combined[i],
            nv=frames_nv[i],
            nr=frames_nr[i],
            pipes=pipes,
            running_cum=hist_cum,
            phase="history",
            probability_pct=it.get("precipitation_probability_pct"),
        )
        hist_cum = fr["cumulative_m3"]
        history_frames.append(fr)

    frames = []
    fc_cum = 0.0
    first_overflow_time = None
    max_affected_roads = 0
    for idx in range(fc_total_frames):
        raw_idx = hist_len + idx
        phase = "recovery" if idx >= len(rain_series) else "forecast"
        fr = build_frame(
            idx=idx,
            time_label=all_fc_times[idx] if idx < len(all_fc_times) else "",
            timestamp=all_fc_ts[idx] if idx < len(all_fc_ts) else None,
            rain_mm_h=all_fc_rain[idx],
            tide_cd_m=tide_series_combined[raw_idx],
            nv=frames_nv[raw_idx],
            nr=frames_nr[raw_idx],
            pipes=pipes,
            running_cum=fc_cum,
            phase=phase,
            probability_pct=all_fc_probs[idx],
        )
        fc_cum = fr["cumulative_m3"]
        if first_overflow_time is None and fr["total_m3"] > 0:
            first_overflow_time = fr["time"]
        if fr["affected_roads"] > max_affected_roads:
            max_affected_roads = fr["affected_roads"]
        frames.append(fr)

    peak_frame = max(frames, key=lambda fr: fr["total_m3"]) if frames else None
    has_overflow = bool(peak_frame and peak_frame["total_m3"] > 0)
    peak = (
        {
            "index": peak_frame["index"],
            "time": peak_frame["time"],
            "timestamp": peak_frame["timestamp"],
            "total_m3": peak_frame["total_m3"],
        }
        if peak_frame
        else {"index": 0, "time": "", "timestamp": None, "total_m3": 0}
    )

    recovery_time = None
    if has_overflow and peak_frame is not None:
        for fr in frames[peak_frame["index"] + 1:]:
            if fr["total_m3"] == 0:
                recovery_time = fr["time"]
                break

    alerts = generate_street_alerts(
        frames,
        source_label=rain_data.get("label", "Forecast"),
        is_assumed_drain=bool(drain_meta.get("is_assumed", True)) if drain_meta else True,
        is_assumed_tide=bool(tide_meta.get("is_assumed", True)) if tide_meta else True,
        mode="forecast",
    )

    avg_block = round(sum(blocks.values()) / len(blocks), 1) if blocks else 0.0

    # Post-processing only (no SWMM logic change): flag slow-draining roads in recovery tail
    tail_frames = [fr for fr in frames if fr.get("is_drain_tail")]
    stagnant_roads = []
    if tail_frames:
        tail_count = len(tail_frames)
        late_frames = tail_frames[-2:]
        road_tail_hits: dict[str, int] = {}
        road_late_max: dict[str, float] = {}
        road_meta: dict[str, dict] = {}
        for fr in tail_frames:
            for r in fr["roads"]:
                pid = r["id"]
                road_meta[pid] = r
                if r["volume"] > 0.5:
                    road_tail_hits[pid] = road_tail_hits.get(pid, 0) + 1
        for fr in late_frames:
            for r in fr["roads"]:
                pid = r["id"]
                if r["volume"] > road_late_max.get(pid, 0.0):
                    road_late_max[pid] = float(r["volume"])
        for pid, hits in road_tail_hits.items():
            late_v = road_late_max.get(pid, 0.0)
            if late_v > 0.5 or (hits / tail_count) >= 0.5:
                r = road_meta[pid]
                stagnant_roads.append({
                    "id": pid,
                    "name": r["name"],
                    "recovery_intervals_wet": hits,
                    "recovery_intervals_total": tail_count,
                    "late_volume_m3": round(late_v),
                    "center": r["center"],
                    "label": "Possible stagnant water (model estimate)",
                })
        stagnant_roads.sort(key=lambda x: (-x["late_volume_m3"], -x["recovery_intervals_wet"]))

    return {
        "status": rain_data.get("status", "ok"),
        "source": rain_data["source"],
        "label": rain_data["label"],
        "note": rain_data.get("note", ""),
        "recovery_label": RECOVERY_LABEL,
        "temporal_resolution": rain_data.get("temporal_resolution"),
        "is_stale": bool(rain_data.get("is_stale", False)),
        "used_fallback": bool(rain_data.get("used_fallback", False)),
        "fallback_reason": rain_data.get("fallback_reason"),
        "warnings": rain_data.get("warnings", []),
        "retrieved_at": rain_data.get("retrieved_at"),
        "window_start": rain_data.get("window_start"),
        "window_end": rain_data.get("window_end"),
        "step_minutes": step_minutes,
        "rain_hours": round((len(rain_series) * step_minutes) / 60.0, 2),
        "drain_hours": DRAIN_HOURS,
        "total_m3": round(fc_cum),
        "history_cumulative_m3": round(hist_cum),
        "has_overflow": has_overflow,
        "first_overflow_time": first_overflow_time,
        "recovery_time": recovery_time,
        "max_affected_roads": max_affected_roads,
        "peak": peak,
        "peak_rain_mm_h": round(max(rain_series, default=0.0), 2),
        "history_frames": history_frames,
        "frames": frames,
        "alerts": alerts,
        "stagnant_roads": stagnant_roads[:10],
        "tide": tide_meta or {
            "availability_status": "assumed",
            "is_assumed": True,
            "current_tide_cd_m": ref_tide_cd,
            "current_tide_msl_m": round(ref_tide_cd + c.CD_TO_MSL_OFFSET_M, 2),
            "datum": c.TIDE_DATUM,
            "source": "Manual / default tide",
            "station": c.TIDE_STATION_NAME,
        },
        "drains": drain_meta or {
            "is_assumed": True,
            "total_drains": len(pipes),
            "avg_blockage_pct": avg_block,
            "transparency_message": drains.TRANSPARENCY_MSG,
        },
        "history_meta": rain_data.get("history_meta", {}),
        "meta": {
            "area_name": meta["area_name"],
            "center": meta["center"],
            "elevation_source": meta["elevation_source"],
            "elevation_datum": meta["elevation_datum"],
            "tide_datum": meta["tide_datum"],
            "tide_msl_m": round(ref_tide_cd + c.CD_TO_MSL_OFFSET_M, 2),
            "cd_to_msl_offset_m": c.CD_TO_MSL_OFFSET_M,
            "design_rainfall_mm_h": c.DESIGN_RAINFALL_MM_H,
            "outfall_diam_m": meta["outfall_diam_m"],
            "continuity_error": continuity,
            "allow_ponding": False,
            "limitations": [
                "SWMM uses ALLOW_PONDING NO; junction overflow volume does not directly equal surface water depth or road accessibility.",
                "Stormwater drain diameters, depths, and blockages are assumed unless verified BMC inspection data is provided.",
                "BMC holding tanks and dewatering pumps at Hindmata are not modeled.",
            ],
        },
    }


def run_forecast(
    tide_cd: float | None = None,
    blockage: int | None = None,
    use_sample: bool = False,
    force_refresh: bool = False,
) -> dict[str, Any]:
    rain_data = get_rainfall_forecast(use_sample=use_sample, force_refresh=force_refresh)
    if rain_data["status"] == "unavailable" or not rain_data["rain_mm_h"]:
        meta, _, pipes, _ = model.load_area()
        tide_info = tide_svc.get_tide_info()
        drain_info = drains.load_drain_conditions()
        return {
            "status": "unavailable",
            "source": rain_data["source"],
            "label": rain_data["label"],
            "note": rain_data["note"],
            "recovery_label": RECOVERY_LABEL,
            "is_stale": True,
            "used_fallback": False,
            "fallback_reason": rain_data.get("fallback_reason"),
            "warnings": rain_data.get("warnings", []),
            "retrieved_at": None,
            "frames": [],
            "history_frames": [],
            "alerts": [],
            "total_m3": 0,
            "history_cumulative_m3": 0,
            "has_overflow": False,
            "peak": {"index": 0, "time": "", "timestamp": None, "total_m3": 0},
            "max_affected_roads": 0,
            "tide": tide_info,
            "drains": {k: v for k, v in drain_info.items() if k not in ("blocks_map", "drains")},
            "meta": {
                "area_name": meta["area_name"],
                "center": meta["center"],
                "elevation_source": meta["elevation_source"],
                "elevation_datum": meta["elevation_datum"],
                "tide_datum": meta["tide_datum"],
                "cd_to_msl_offset_m": c.CD_TO_MSL_OFFSET_M,
                "design_rainfall_mm_h": c.DESIGN_RAINFALL_MM_H,
                "outfall_diam_m": meta["outfall_diam_m"],
            },
        }

    if tide_cd is None:
        all_ts = [it["timestamp"] for it in rain_data.get("history_intervals", []) if it.get("timestamp")]
        all_ts += [t for t in rain_data.get("timestamps", []) if t]
        tide_info = tide_svc.get_tide_info(timestamps=all_ts if all_ts else None)
        if tide_info.get("series"):
            tide_input: float | list[float] = [row["tide_cd_m"] for row in tide_info["series"]]
        else:
            tide_input = float(tide_info["current_tide_cd_m"])
    else:
        tide_input = float(tide_cd)
        tide_info = {
            "availability_status": "manual_override",
            "is_assumed": True,
            "current_tide_cd_m": tide_input,
            "current_tide_msl_m": round(tide_input + c.CD_TO_MSL_OFFSET_M, 2),
            "datum": c.TIDE_DATUM,
            "source": "Manual override",
            "station": c.TIDE_STATION_NAME,
            "notes": ["Using explicit tide override."],
        }

    if blockage is None:
        full_drains = drains.load_drain_conditions()
        blocks_input: int | dict[str, int] = full_drains["blocks_map"]
        drain_summary = {k: v for k, v in full_drains.items() if k not in ("blocks_map", "drains")}
    else:
        blocks_input = int(blockage)
        _, _, pipes, _ = model.load_area()
        drain_summary = {
            "total_drains": len(pipes),
            "known_conditions": 0,
            "assumed_conditions": len(pipes),
            "avg_blockage_pct": float(blockage),
            "is_assumed": True,
            "source_file": "manual_override",
            "transparency_message": drains.TRANSPARENCY_MSG,
        }

    return simulate_forecast(
        rain_data=rain_data,
        tide_cd=tide_input,
        blockage=blocks_input,
        tide_meta=tide_info,
        drain_meta=drain_summary,
    )
