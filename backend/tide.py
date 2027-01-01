"""Modular tide provider service for Mumbai Harbour / Apollo Bandar.

Supports three sources in priority order:
  1. Verified tide prediction API (when configured via TIDE_API_URL env var; none configured by default).
  2. Imported verified tide timetable (backend/data/tide_timetable.json or .csv).
  3. Explicitly configured assumed tide (DEFAULT_ASSUMED_TIDE_CD_M) as a degraded condition.

Never fabricates tide predictions and never uses ocean wave height as tide height.
Preserves Mumbai Chart Datum conversion: tide_msl = tide_cd + CD_TO_MSL_OFFSET_M (-2.50 m).
"""
from __future__ import annotations

import csv
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import config as c
import weather

DATA_DIR = Path(__file__).parent / "data"
TIMETABLE_JSON = DATA_DIR / c.TIDE_TIMETABLE_FILE
TIMETABLE_CSV = DATA_DIR / "tide_timetable.csv"


def _load_timetable() -> list[dict[str, Any]] | None:
    entries: list[dict[str, Any]] = []
    if TIMETABLE_JSON.exists():
        raw = json.loads(TIMETABLE_JSON.read_text(encoding="utf-8"))
        rows = raw.get("entries", raw) if isinstance(raw, dict) else raw
        if not isinstance(rows, list):
            return None
        for r in rows:
            dt = weather.parse_iso_ist(str(r["timestamp"]))
            entries.append({
                "dt": dt,
                "timestamp": dt.isoformat(),
                "height_m": float(r["height_m"]),
                "datum": str(r.get("datum", c.TIDE_DATUM)),
                "station": str(r.get("station", c.TIDE_STATION_NAME)),
                "source": str(r.get("source", TIMETABLE_JSON.name)),
                "prediction_type": str(r.get("prediction_type", "prediction")),
            })
    elif TIMETABLE_CSV.exists():
        with TIMETABLE_CSV.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for r in reader:
                dt = weather.parse_iso_ist(str(r["timestamp"]))
                entries.append({
                    "dt": dt,
                    "timestamp": dt.isoformat(),
                    "height_m": float(r["height_m"]),
                    "datum": str(r.get("datum", c.TIDE_DATUM)),
                    "station": str(r.get("station", c.TIDE_STATION_NAME)),
                    "source": str(r.get("source", TIMETABLE_CSV.name)),
                    "prediction_type": str(r.get("prediction_type", "prediction")),
                })
    else:
        return None
    if not entries:
        return None
    entries.sort(key=lambda e: e["dt"])
    return entries


def _interpolate_entry(target_dt: datetime, entries: list[dict[str, Any]]) -> float | None:
    if target_dt < entries[0]["dt"] or target_dt > entries[-1]["dt"]:
        return None
    for i, e in enumerate(entries):
        if e["dt"] == target_dt:
            return e["height_m"]
        if e["dt"] > target_dt:
            prev = entries[i - 1]
            span_s = (e["dt"] - prev["dt"]).total_seconds()
            if span_s <= 0:
                return prev["height_m"]
            frac = (target_dt - prev["dt"]).total_seconds() / span_s
            return prev["height_m"] + frac * (e["height_m"] - prev["height_m"])
    return entries[-1]["height_m"]


def _is_datum_compatible(datum: str) -> bool:
    d = datum.lower()
    return ("chart datum" in d) or ("cd" in d) or ("msl" in d)


def _to_cd_m(height_m: float, datum: str) -> float:
    d = datum.lower()
    if "msl" in d and "cd" not in d and "chart datum" not in d:
        return height_m - c.CD_TO_MSL_OFFSET_M
    return height_m


def get_tide_info(timestamps: list[str] | None = None, now: datetime | None = None) -> dict[str, Any]:
    ref_dt = (now or weather.now_ist()).astimezone(weather.IST)
    api_url = os.getenv("TIDE_API_URL", "").strip()
    timetable_entries = _load_timetable()

    if timetable_entries:
        sample = timetable_entries[0]
        if _is_datum_compatible(sample["datum"]):
            cur_raw = _interpolate_entry(ref_dt, timetable_entries)
            if cur_raw is not None:
                cur_cd = _to_cd_m(cur_raw, sample["datum"])
                series = []
                in_range = True
                if timestamps:
                    for ts in timestamps:
                        dt = weather.parse_iso_ist(ts)
                        val = _interpolate_entry(dt, timetable_entries)
                        if val is None:
                            in_range = False
                            break
                        v_cd = _to_cd_m(val, sample["datum"])
                        series.append({
                            "timestamp": dt.isoformat(),
                            "time_ist": dt.strftime("%H:%M"),
                            "tide_cd_m": round(v_cd, 3),
                            "tide_msl_m": round(v_cd + c.CD_TO_MSL_OFFSET_M, 3),
                        })
                if in_range:
                    return {
                        "availability_status": "available",
                        "is_assumed": False,
                        "is_verified": True,
                        "current_tide_cd_m": round(cur_cd, 3),
                        "current_tide_msl_m": round(cur_cd + c.CD_TO_MSL_OFFSET_M, 3),
                        "unit": "m",
                        "datum": c.TIDE_DATUM,
                        "cd_to_msl_offset_m": c.CD_TO_MSL_OFFSET_M,
                        "station": sample["station"],
                        "source": sample["source"],
                        "prediction_type": sample["prediction_type"],
                        "timestamp": ref_dt.isoformat(),
                        "series": series,
                        "notes": [f"Linearly interpolated from verified timetable ({sample['source']})."],
                    }

    assumed_cd = float(os.getenv("DEFAULT_ASSUMED_TIDE_CD_M", str(c.DEFAULT_ASSUMED_TIDE_CD_M)))
    assumed_msl = assumed_cd + c.CD_TO_MSL_OFFSET_M
    series = []
    if timestamps:
        for ts in timestamps:
            dt = weather.parse_iso_ist(ts)
            series.append({
                "timestamp": dt.isoformat(),
                "time_ist": dt.strftime("%H:%M"),
                "tide_cd_m": assumed_cd,
                "tide_msl_m": round(assumed_msl, 3),
            })

    reason = (
        f"Configured tide API ({api_url}) is not implemented without credentials."
        if api_url
        else "No verified live tide API or covering Mumbai timetable file is configured."
    )
    return {
        "availability_status": "assumed",
        "is_assumed": True,
        "is_verified": False,
        "current_tide_cd_m": assumed_cd,
        "current_tide_msl_m": round(assumed_msl, 3),
        "unit": "m",
        "datum": c.TIDE_DATUM,
        "cd_to_msl_offset_m": c.CD_TO_MSL_OFFSET_M,
        "station": c.TIDE_STATION_NAME,
        "source": "Assumed constant tide (fallback condition)",
        "prediction_type": "assumed",
        "timestamp": ref_dt.isoformat(),
        "series": series,
        "notes": [
            reason,
            f"Using assumed tide {assumed_cd:.2f} m CD ({assumed_msl:.2f} m MSL). "
            "Modeled flood risk is conditional on this assumption.",
        ],
    }
