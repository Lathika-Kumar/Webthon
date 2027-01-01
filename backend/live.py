"""Live Monitoring orchestrator for GET /api/live.

Combines:
  - Current weather conditions (Open-Meteo via weather.py)
  - Recent 6-hour rainfall history warm-up
  - Available tide info (via tide.py)
  - Configured drain conditions (via drains.py)
  - Continuous PySWMM simulation over historical rainfall to estimate current hydraulic state

Never fabricates weather, tide, or flood observations.
"""
from __future__ import annotations

from typing import Any

import config as c
import drains
import forecast
import model
import tide as tide_svc
import weather


def get_live_status(force_refresh: bool = False) -> dict[str, Any]:
    meta, _, pipes, _ = model.load_area()
    snap = weather.get_weather_snapshot(force_refresh=force_refresh)
    full_drains = drains.load_drain_conditions()
    drain_summary = {k: v for k, v in full_drains.items() if k not in ("blocks_map", "drains")}

    hist = snap.get("history") or {}
    hist_intervals = hist.get("intervals") or []
    hist_ts = [it["timestamp"] for it in hist_intervals if it.get("timestamp")]
    tide_info = tide_svc.get_tide_info(timestamps=hist_ts if hist_ts else None)

    sim_timestamp = weather.now_ist().isoformat()

    if snap["status"] == "unavailable":
        return {
            "status": "unavailable",
            "location": snap.get("location", c.AREA_NAME),
            "simulation_timestamp": sim_timestamp,
            "weather": snap,
            "tide": tide_info,
            "drains": drain_summary,
            "simulation": {
                "status": "unavailable",
                "engine": "PySWMM DYNWAVE",
                "overall_risk": "Unknown",
                "current_overflow_rate_m3_s": None,
                "latest_interval_overflow_m3": None,
                "cumulative_history_overflow_m3": None,
                "affected_roads": 0,
                "overflowing_junctions": 0,
                "roads": [],
                "critical_junctions": [],
                "history_frames": [],
                "empty_state_message": "Weather data is currently unavailable; live hydraulic simulation was not run.",
            },
            "alerts": [],
            "warnings": snap.get("warnings", ["Weather data unavailable."]),
            "meta": {
                "area_name": meta["area_name"],
                "center": meta["center"],
                "elevation_source": meta["elevation_source"],
                "elevation_datum": meta["elevation_datum"],
                "tide_datum": meta["tide_datum"],
                "cd_to_msl_offset_m": c.CD_TO_MSL_OFFSET_M,
                "design_rainfall_mm_h": c.DESIGN_RAINFALL_MM_H,
                "outfall_diam_m": meta["outfall_diam_m"],
                "allow_ponding": False,
            },
        }

    # Prepare rainfall history series for continuous SWMM warm-up
    rain_series = [float(it["intensity_mm_h"]) for it in hist_intervals if it.get("intensity_mm_h") is not None]
    if not rain_series:
        cur = snap.get("current") or {}
        cur_intensity = float(cur.get("rainfall_intensity_mm_h") or 0.0)
        rain_series = [cur_intensity]
        init_method = "single_current_interval_no_history"
    else:
        init_method = "continuous_swmm_history_warmup"

    if tide_info.get("series"):
        tide_series: float | list[float] = [row["tide_cd_m"] for row in tide_info["series"]]
    else:
        tide_series = float(tide_info["current_tide_cd_m"])

    # Run continuous SWMM over recent rainfall history (no extra drain tail)
    frames_nv, frames_nr, continuity = forecast._run_swmm_timeseries(
        rain_series=rain_series,
        tide_cd_series=tide_series,
        blocks=full_drains["blocks_map"],
        step_minutes=c.FORECAST_STEP_MINUTES,
        drain_hours=0,
    )

    # Build history frames and identify the latest interval state
    running_cum = 0.0
    history_frames: list[dict[str, Any]] = []
    for i in range(len(rain_series)):
        it = hist_intervals[i] if i < len(hist_intervals) else {}
        t_val = tide_series[i] if isinstance(tide_series, list) and i < len(tide_series) else float(tide_info["current_tide_cd_m"])
        fr = forecast.build_frame(
            idx=i,
            time_label=it.get("time_ist", snap.get("current", {}).get("valid_time_ist", "")),
            timestamp=it.get("timestamp", snap.get("valid_at")),
            rain_mm_h=rain_series[i],
            tide_cd_m=t_val,
            nv=frames_nv[i],
            nr=frames_nr[i],
            pipes=pipes,
            running_cum=running_cum,
            phase="history",
            probability_pct=it.get("precipitation_probability_pct"),
        )
        running_cum = fr["cumulative_m3"]
        history_frames.append(fr)

    latest = history_frames[-1]
    latest_nv = frames_nv[-1]
    latest_nr = frames_nr[-1]

    # Critical junctions (top 5 by latest interval overflow)
    critical_junctions = sorted(
        [
            {
                "node_id": nid,
                "overflow_m3": round(vol, 2),
                "overflow_rate_m3_s": round(latest_nr.get(nid, 0.0), 4),
            }
            for nid, vol in latest_nv.items()
            if vol > 0.01
        ],
        key=lambda x: -x["overflow_m3"],
    )[:5]

    sev_rank = {"Severe": 3, "High": 2, "Moderate": 1, "Low": 0}
    worst_sev = "Low"
    for r in latest["roads"]:
        if sev_rank[r["severity"]] > sev_rank[worst_sev]:
            worst_sev = r["severity"]

    alerts = forecast.generate_street_alerts(
        [{**latest, "phase": "current"}],
        source_label="Open-Meteo weather model estimate + SWMM",
        is_assumed_drain=drain_summary["is_assumed"],
        is_assumed_tide=tide_info["is_assumed"],
        mode="live",
    )

    empty_msg = (
        "No modeled overflow under the current input conditions."
        if latest["total_m3"] == 0
        else None
    )

    warnings = list(snap.get("warnings", []))
    if hist.get("status") != "complete":
        warnings.append(
            f"Recent rainfall history is {hist.get('status', 'incomplete')} "
            f"({hist.get('interval_count', 0)}/{hist.get('expected_interval_count', 24)} intervals)."
        )
    if tide_info["is_assumed"]:
        warnings.append(
            f"Tide is assumed ({tide_info['current_tide_cd_m']:.2f} m CD); no verified live tide feed is configured."
        )

    return {
        "status": "stale" if snap.get("is_stale") else "ok",
        "location": snap.get("location", c.AREA_NAME),
        "simulation_timestamp": sim_timestamp,
        "weather": {
            "status": snap["status"],
            "provider": snap.get("provider"),
            "data_type": snap.get("data_type"),
            "cache_status": snap.get("cache_status"),
            "is_stale": snap.get("is_stale"),
            "cache_age_seconds": snap.get("cache_age_seconds"),
            "retrieved_at": snap.get("retrieved_at"),
            "valid_at": snap.get("valid_at"),
            "refresh_interval_minutes": weather.weather_refresh_minutes(),
            "requested_coordinates": snap.get("requested_coordinates"),
            "provider_grid_coordinates": snap.get("provider_grid_coordinates"),
            "current": snap.get("current"),
            "history": {
                "status": hist.get("status"),
                "is_complete": hist.get("is_complete"),
                "interval_count": hist.get("interval_count"),
                "expected_interval_count": hist.get("expected_interval_count"),
                "total_precipitation_mm": hist.get("total_precipitation_mm"),
                "temporal_resolution": hist.get("temporal_resolution"),
                "intervals": hist_intervals,
            },
        },
        "tide": tide_info,
        "drains": drain_summary,
        "simulation": {
            "status": "ok",
            "engine": "PySWMM DYNWAVE",
            "label": "SWMM Simulated (Current Weather Model Estimate)",
            "initialization_method": init_method,
            "overall_risk": worst_sev,
            "current_overflow_rate_m3_s": latest["overflow_rate_m3_s"],
            "latest_interval_overflow_m3": latest["total_m3"],
            "cumulative_history_overflow_m3": round(running_cum),
            "affected_roads": latest["affected_roads"],
            "overflowing_junctions": latest["overflowing_junctions"],
            "roads": latest["roads"],
            "critical_junctions": critical_junctions,
            "history_summary_series": [
                {
                    "time": fr["time"],
                    "timestamp": fr["timestamp"],
                    "rain_mm_h": fr["rain_mm_h"],
                    "overflow_m3": fr["total_m3"],
                    "affected_roads": fr["affected_roads"],
                }
                for fr in history_frames
            ],
            "empty_state_message": empty_msg,
            "continuity_error": continuity,
        },
        "alerts": alerts,
        "warnings": warnings,
        "meta": {
            "area_name": meta["area_name"],
            "center": meta["center"],
            "elevation_source": meta["elevation_source"],
            "elevation_datum": meta["elevation_datum"],
            "tide_datum": meta["tide_datum"],
            "tide_msl_m": tide_info["current_tide_msl_m"],
            "cd_to_msl_offset_m": c.CD_TO_MSL_OFFSET_M,
            "design_rainfall_mm_h": c.DESIGN_RAINFALL_MM_H,
            "outfall_diam_m": meta["outfall_diam_m"],
            "continuity_error": continuity,
            "allow_ponding": False,
            "limitations": [
                "Model-estimated weather is not a direct weather station observation.",
                "Simulated flooding is not physically detected flooding.",
                "SWMM uses ALLOW_PONDING NO; junction overflow volume is not surface water depth.",
                "BMC holding tanks and dewatering pumps at Hindmata are not modeled.",
            ],
        },
    }
