"""Shared Open-Meteo weather service: current conditions, recent rainfall history,
upcoming 3-hour forecast, strict timestamp validation, unit conversion, caching,
deduplication, and stale-cache fallback without invented weather data.
"""
from __future__ import annotations

import json
import os
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

import config as c
import model

try:
    from zoneinfo import ZoneInfo
    IST = ZoneInfo(c.TIMEZONE_NAME)
except Exception:
    IST = timezone(timedelta(hours=5, minutes=30), name=c.TIMEZONE_NAME)

# WMO Weather interpretation codes (Open-Meteo standard)
WMO_WEATHER_CODES: dict[int, tuple[str, str]] = {
    0: ("Clear sky", "sun"),
    1: ("Mainly clear", "partly-cloudy"),
    2: ("Partly cloudy", "partly-cloudy"),
    3: ("Overcast", "cloud"),
    45: ("Fog", "fog"),
    48: ("Depositing rime fog", "fog"),
    51: ("Light drizzle", "drizzle"),
    53: ("Moderate drizzle", "drizzle"),
    55: ("Dense drizzle", "drizzle"),
    56: ("Light freezing drizzle", "drizzle"),
    57: ("Dense freezing drizzle", "drizzle"),
    61: ("Slight rain", "rain"),
    63: ("Moderate rain", "rain"),
    65: ("Heavy rain", "rain-heavy"),
    66: ("Light freezing rain", "rain"),
    67: ("Heavy freezing rain", "rain-heavy"),
    71: ("Slight snow fall", "cloud"),
    73: ("Moderate snow fall", "cloud"),
    75: ("Heavy snow fall", "cloud"),
    77: ("Snow grains", "cloud"),
    80: ("Slight rain showers", "rain"),
    81: ("Moderate rain showers", "rain"),
    82: ("Violent rain showers", "rain-heavy"),
    85: ("Slight snow showers", "cloud"),
    86: ("Heavy snow showers", "cloud"),
    95: ("Thunderstorm", "storm"),
    96: ("Thunderstorm with slight hail", "storm"),
    99: ("Thunderstorm with heavy hail", "storm"),
}


def weather_refresh_minutes() -> int:
    return int(os.getenv("WEATHER_REFRESH_MINUTES", str(c.WEATHER_REFRESH_MINUTES)))


def weather_cache_ttl_seconds() -> int:
    return int(os.getenv("WEATHER_CACHE_TTL_SECONDS", str(c.WEATHER_CACHE_TTL_SECONDS)))


def weather_timeout_seconds() -> float:
    return float(os.getenv("WEATHER_TIMEOUT_SECONDS", str(c.WEATHER_TIMEOUT_SECONDS)))


def weather_max_retries() -> int:
    return int(os.getenv("WEATHER_MAX_RETRIES", str(c.WEATHER_MAX_RETRIES)))


def describe_wmo_code(code: int | None) -> tuple[str, str]:
    if code is None:
        return ("Unknown", "cloud")
    return WMO_WEATHER_CODES.get(int(code), (f"Weather code {code}", "cloud"))


def now_ist() -> datetime:
    return datetime.now(IST)


def parse_iso_ist(raw: str) -> datetime:
    """Parse an ISO-8601 date/time string into a timezone-aware Asia/Kolkata datetime."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"Invalid timestamp string: {raw!r}")
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def precip_to_intensity_mm_h(precip_mm: float | None, interval_minutes: float) -> float | None:
    """Convert accumulated precipitation (mm) over interval_minutes into intensity (mm/h)."""
    if interval_minutes is None or float(interval_minutes) <= 0:
        raise ValueError(f"Invalid precipitation interval_minutes: {interval_minutes!r}")
    if precip_mm is None:
        return None
    val = float(precip_mm)
    if val < 0:
        raise ValueError(f"Precipitation cannot be negative: {val!r}")
    return val * (60.0 / float(interval_minutes))


def precip_seconds_to_intensity_mm_h(precip_mm: float | None, interval_seconds: float) -> float | None:
    """Convert accumulated precipitation (mm) over interval_seconds into intensity (mm/h)."""
    if interval_seconds is None or float(interval_seconds) <= 0:
        raise ValueError(f"Invalid precipitation interval_seconds: {interval_seconds!r}")
    if precip_mm is None:
        return None
    val = float(precip_mm)
    if val < 0:
        raise ValueError(f"Precipitation cannot be negative: {val!r}")
    return val * (3600.0 / float(interval_seconds))


def disaggregate_hourly_to_15min(hourly_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Disaggregate hourly accumulated precipitation into 4 x 15-minute intervals preserving volume."""
    out: list[dict[str, Any]] = []
    for item in hourly_items:
        base_dt = parse_iso_ist(item["timestamp"])
        p_mm = item.get("precipitation_mm")
        rain_mm = item.get("rain_mm")
        prob = item.get("precipitation_probability_pct")
        step_p = None if p_mm is None else float(p_mm) / 4.0
        step_r = None if rain_mm is None else float(rain_mm) / 4.0
        intensity = precip_to_intensity_mm_h(step_p, 15.0)
        for q in range(4):
            dt = base_dt + timedelta(minutes=15 * q)
            out.append({
                "timestamp": dt.isoformat(),
                "time_ist": dt.strftime("%H:%M"),
                "precipitation_mm": step_p,
                "rain_mm": step_r,
                "intensity_mm_h": intensity,
                "interval_minutes": 15,
                "precipitation_probability_pct": prob,
                "temporal_resolution": "hourly_derived",
            })
    return out


def _validate_and_extract_series(
    block: dict[str, Any] | None,
    interval_minutes: int,
    include_prob: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    if not block or not isinstance(block, dict):
        return [], warnings
    raw_times = block.get("time")
    raw_precip = block.get("precipitation")
    if not isinstance(raw_times, list) or not isinstance(raw_precip, list):
        return [], warnings
    if len(raw_times) != len(raw_precip):
        raise ValueError(
            f"Mismatched Open-Meteo series lengths: time={len(raw_times)}, precipitation={len(raw_precip)}"
        )

    raw_rain = block.get("rain")
    raw_prob = block.get("precipitation_probability") if include_prob else None
    if isinstance(raw_rain, list) and len(raw_rain) != len(raw_times):
        warnings.append("Open-Meteo 'rain' array length mismatch; ignoring separate rain field.")
        raw_rain = None
    if isinstance(raw_prob, list) and len(raw_prob) != len(raw_times):
        warnings.append("Open-Meteo 'precipitation_probability' array length mismatch; ignoring probability field.")
        raw_prob = None

    by_ts: dict[datetime, dict[str, Any]] = {}
    dup_count = 0
    for i, t_str in enumerate(raw_times):
        dt = parse_iso_ist(str(t_str))
        if dt in by_ts:
            dup_count += 1
            continue
        p_val = raw_precip[i]
        p_mm = None if p_val is None else max(0.0, float(p_val))
        r_mm = None
        if isinstance(raw_rain, list) and raw_rain[i] is not None:
            r_mm = max(0.0, float(raw_rain[i]))
        prob = None
        if isinstance(raw_prob, list) and raw_prob[i] is not None:
            prob = float(raw_prob[i])
        by_ts[dt] = {
            "dt": dt,
            "timestamp": dt.isoformat(),
            "time_ist": dt.strftime("%H:%M"),
            "precipitation_mm": p_mm,
            "rain_mm": r_mm,
            "intensity_mm_h": precip_to_intensity_mm_h(p_mm, float(interval_minutes)),
            "interval_minutes": interval_minutes,
            "precipitation_probability_pct": prob,
            "temporal_resolution": "minutely_15" if interval_minutes == 15 else "hourly",
        }
    if dup_count > 0:
        warnings.append(f"Removed {dup_count} duplicate timestamp(s) from provider series.")
    return [by_ts[k] for k in sorted(by_ts.keys())], warnings


def _check_continuity(items: list[dict[str, Any]], expected_step_min: int) -> list[str]:
    gaps: list[str] = []
    for prev, curr in zip(items, items[1:]):
        diff_min = (parse_iso_ist(curr["timestamp"]) - parse_iso_ist(prev["timestamp"])).total_seconds() / 60.0
        if abs(diff_min - expected_step_min) > 1e-6:
            gaps.append(
                f"Gap between {prev['timestamp']} and {curr['timestamp']} ({diff_min:.0f} min, expected {expected_step_min} min)"
            )
    return gaps


def _attach_hourly_probabilities(items_15: list[dict[str, Any]], hourly_items: list[dict[str, Any]]) -> None:
    if not hourly_items:
        return
    prob_by_hour: dict[str, float | None] = {}
    for h in hourly_items:
        dt = parse_iso_ist(h["timestamp"])
        prob_by_hour[dt.strftime("%Y-%m-%dT%H")] = h.get("precipitation_probability_pct")
    for item in items_15:
        if item.get("precipitation_probability_pct") is not None:
            continue
        dt = parse_iso_ist(item["timestamp"])
        key = dt.strftime("%Y-%m-%dT%H")
        if key in prob_by_hour:
            item["precipitation_probability_pct"] = prob_by_hour[key]


def build_open_meteo_url(
    lat: float,
    lon: float,
    history_hours: int | None = None,
    forecast_hours: int | None = None,
) -> str:
    hist_h = history_hours if history_hours is not None else c.RAINFALL_HISTORY_HOURS
    fc_h = forecast_hours if forecast_hours is not None else c.FORECAST_HOURS
    past_m15 = (hist_h + 2) * 4
    fc_m15 = (fc_h + 3) * 4
    params = {
        "latitude": f"{lat:.6f}",
        "longitude": f"{lon:.6f}",
        "current": ",".join([
            "temperature_2m",
            "relative_humidity_2m",
            "precipitation",
            "rain",
            "weather_code",
            "wind_speed_10m",
            "cloud_cover",
            "surface_pressure",
        ]),
        "minutely_15": "precipitation,rain",
        "hourly": "precipitation,rain,precipitation_probability,temperature_2m,relative_humidity_2m,weather_code",
        "past_minutely_15": str(past_m15),
        "forecast_minutely_15": str(fc_m15),
        "past_hours": str(hist_h + 2),
        "forecast_hours": str(fc_h + 4),
        "timezone": c.TIMEZONE_NAME,
    }
    return f"{c.WEATHER_API_BASE_URL}?{urllib.parse.urlencode(params)}"


def parse_open_meteo_payload(
    payload: dict[str, Any],
    requested_lat: float,
    requested_lon: float,
    retrieved_at: datetime | None = None,
    reference_time: datetime | None = None,
    history_hours: int | None = None,
    forecast_hours: int | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Open-Meteo response must be a JSON object.")

    retrieved = (retrieved_at or now_ist()).astimezone(IST)
    ref_time = (reference_time or retrieved).astimezone(IST)
    hist_h = history_hours if history_hours is not None else c.RAINFALL_HISTORY_HOURS
    fc_h = forecast_hours if forecast_hours is not None else c.FORECAST_HOURS
    hist_steps = (hist_h * 60) // c.FORECAST_STEP_MINUTES
    min_hist_steps = (c.MIN_RAINFALL_HISTORY_HOURS * 60) // c.FORECAST_STEP_MINUTES
    fc_steps = (fc_h * 60) // c.FORECAST_STEP_MINUTES

    warnings: list[str] = []

    cur_raw = payload.get("current") or {}
    cur_units = payload.get("current_units") or {}
    if not isinstance(cur_raw, dict):
        raise ValueError("Invalid 'current' section in Open-Meteo response.")

    cur_ts_str = cur_raw.get("time")
    cur_dt = parse_iso_ist(cur_ts_str) if cur_ts_str else None
    cur_interval_s = int(cur_raw.get("interval") or 900)
    cur_precip = None if cur_raw.get("precipitation") is None else float(cur_raw["precipitation"])
    cur_rain = None if cur_raw.get("rain") is None else float(cur_raw["rain"])
    cur_intensity = precip_seconds_to_intensity_mm_h(cur_precip, cur_interval_s)
    wmo_code = cur_raw.get("weather_code")
    wmo_desc, wmo_icon = describe_wmo_code(wmo_code)

    current = {
        "valid_timestamp": cur_dt.isoformat() if cur_dt else None,
        "valid_time_ist": cur_dt.strftime("%H:%M") if cur_dt else None,
        "interval_seconds": cur_interval_s,
        "interval_minutes": round(cur_interval_s / 60.0, 2),
        "temperature_c": cur_raw.get("temperature_2m"),
        "relative_humidity_pct": cur_raw.get("relative_humidity_2m"),
        "precipitation_mm": cur_precip,
        "rain_mm": cur_rain,
        "rainfall_intensity_mm_h": cur_intensity,
        "wind_speed_kmh": cur_raw.get("wind_speed_10m"),
        "cloud_cover_pct": cur_raw.get("cloud_cover"),
        "surface_pressure_hpa": cur_raw.get("surface_pressure"),
        "weather_code": wmo_code,
        "weather_description": wmo_desc,
        "weather_icon": wmo_icon,
        "units": {
            "temperature": cur_units.get("temperature_2m", "°C"),
            "humidity": cur_units.get("relative_humidity_2m", "%"),
            "precipitation": cur_units.get("precipitation", "mm"),
            "wind_speed": cur_units.get("wind_speed_10m", "km/h"),
            "cloud_cover": cur_units.get("cloud_cover", "%"),
            "pressure": cur_units.get("surface_pressure", "hPa"),
            "rainfall_intensity": "mm/h",
        },
        "data_type": "weather_model_estimate",
    }

    if current["temperature_c"] is None or current["valid_timestamp"] is None:
        warnings.append("Some current weather fields are missing from the Open-Meteo response.")

    hourly_items, h_warn = _validate_and_extract_series(payload.get("hourly"), interval_minutes=60, include_prob=True)
    warnings.extend(h_warn)

    m15_items, m15_warn = _validate_and_extract_series(payload.get("minutely_15"), interval_minutes=15, include_prob=False)
    warnings.extend(m15_warn)

    temporal_resolution = "minutely_15"
    active_items: list[dict[str, Any]] = []
    if m15_items:
        _attach_hourly_probabilities(m15_items, hourly_items)
        active_items = m15_items
        warnings.append(
            "Open-Meteo 15-min data for India may be interpolated from hourly weather model outputs; "
            "it is a model estimate, not a direct rain-gauge observation."
        )
    elif hourly_items:
        temporal_resolution = "hourly_derived"
        active_items = disaggregate_hourly_to_15min(hourly_items)
        warnings.append(
            "15-minute data unavailable; derived 15-minute intervals from hourly forecast preserving total volume."
        )
    else:
        raise ValueError("Open-Meteo response contained neither minutely_15 nor hourly precipitation data.")

    valid_items = [item for item in active_items if item.get("intensity_mm_h") is not None]
    dropped_none = len(active_items) - len(valid_items)
    if dropped_none > 0:
        warnings.append(f"Excluded {dropped_none} interval(s) with missing precipitation values.")
    if not valid_items:
        raise ValueError("All precipitation intervals from Open-Meteo had missing values.")

    cutoff = cur_dt if (cur_dt is not None and abs((ref_time - cur_dt).total_seconds()) <= 7200) else ref_time

    def _clean(item: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in item.items() if k != "dt"}

    completed = [it for it in valid_items if parse_iso_ist(it["timestamp"]) <= cutoff]
    future = [it for it in valid_items if parse_iso_ist(it["timestamp"]) > cutoff]

    history_slice = completed[-hist_steps:] if completed else []
    forecast_slice = future[:fc_steps] if future else []

    fc_resolution = temporal_resolution
    if len(forecast_slice) < fc_steps and temporal_resolution == "minutely_15" and hourly_items:
        derived_hourly = [
            it for it in disaggregate_hourly_to_15min(hourly_items)
            if it.get("intensity_mm_h") is not None and parse_iso_ist(it["timestamp"]) > cutoff
        ]
        if len(derived_hourly) > len(forecast_slice):
            forecast_slice = derived_hourly[:fc_steps]
            fc_resolution = "hourly_derived"
            warnings.append(
                "Used hourly-derived disaggregation for upcoming forecast because 15-min forecast was incomplete."
            )

    hist_gaps = _check_continuity(history_slice, 15)
    fc_gaps = _check_continuity(forecast_slice, 15)
    warnings.extend(hist_gaps)
    warnings.extend(fc_gaps)

    hist_complete = len(history_slice) >= hist_steps and not hist_gaps
    if len(history_slice) == 0:
        hist_status = "unavailable"
        warnings.append("No recent rainfall history intervals were returned.")
    elif len(history_slice) < min_hist_steps:
        hist_status = "partial"
        warnings.append(
            f"Only {len(history_slice)} of {hist_steps} historical 15-min intervals available (< {c.MIN_RAINFALL_HISTORY_HOURS}h)."
        )
    elif not hist_complete:
        hist_status = "partial"
    else:
        hist_status = "complete"

    fc_complete = len(forecast_slice) >= fc_steps and not fc_gaps
    if len(forecast_slice) == 0:
        fc_status = "unavailable"
        warnings.append("No future rainfall forecast intervals were returned.")
    elif not fc_complete:
        fc_status = "partial"
        warnings.append(f"Only {len(forecast_slice)} of {fc_steps} future 15-min forecast intervals available.")
    else:
        fc_status = "available"

    hist_total_mm = sum(float(it["precipitation_mm"]) for it in history_slice)
    fc_total_mm = sum(float(it["precipitation_mm"]) for it in forecast_slice)
    fc_peak_mm_h = max((float(it["intensity_mm_h"]) for it in forecast_slice), default=0.0)
    fc_max_prob = max(
        (float(it["precipitation_probability_pct"]) for it in forecast_slice if it.get("precipitation_probability_pct") is not None),
        default=None,
    )

    return {
        "status": "ok",
        "provider": "Open-Meteo",
        "provider_url": c.WEATHER_API_BASE_URL,
        "data_type": "weather_model_estimate",
        "timezone": c.TIMEZONE_NAME,
        "requested_coordinates": {"latitude": requested_lat, "longitude": requested_lon},
        "provider_grid_coordinates": {
            "latitude": payload.get("latitude"),
            "longitude": payload.get("longitude"),
        },
        "retrieved_at": retrieved.isoformat(),
        "valid_at": current["valid_timestamp"],
        "cache_status": "fresh",
        "is_stale": False,
        "warnings": warnings,
        "current": current,
        "history": {
            "status": hist_status,
            "is_complete": hist_complete,
            "lookback_hours_requested": hist_h,
            "interval_count": len(history_slice),
            "expected_interval_count": hist_steps,
            "total_precipitation_mm": hist_total_mm,
            "temporal_resolution": temporal_resolution,
            "data_type": "previous_weather_model_estimate",
            "intervals": [_clean(it) for it in history_slice],
        },
        "forecast": {
            "status": fc_status,
            "is_complete": fc_complete,
            "horizon_hours_requested": fc_h,
            "interval_count": len(forecast_slice),
            "expected_interval_count": fc_steps,
            "total_precipitation_mm": fc_total_mm,
            "max_intensity_mm_h": fc_peak_mm_h,
            "max_precipitation_probability_pct": fc_max_prob,
            "temporal_resolution": fc_resolution,
            "window_start": forecast_slice[0]["timestamp"] if forecast_slice else None,
            "window_end": (parse_iso_ist(forecast_slice[-1]["timestamp"]) + timedelta(minutes=15)).isoformat() if forecast_slice else None,
            "data_type": "weather_model_forecast",
            "intervals": [_clean(it) for it in forecast_slice],
        },
    }


def _fetch_open_meteo_http(url: str, timeout_s: float) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "FloodTwinAI/2.0"})
    ssl_ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout_s, context=ssl_ctx) as resp:
        status = getattr(resp, "status", 200)
        if status != 200:
            raise RuntimeError(f"Open-Meteo returned HTTP {status}")
        raw = resp.read().decode("utf-8")
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError("Open-Meteo returned non-object JSON payload.")
    if payload.get("error"):
        raise RuntimeError(f"Open-Meteo API error: {payload.get('reason', 'unknown')}")
    return payload


class WeatherService:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cache: dict[str, Any] | None = None
        self._cache_epoch: float = 0.0
        self._last_error: str | None = None

    def clear_cache(self) -> None:
        with self._lock:
            self._cache = None
            self._cache_epoch = 0.0
            self._last_error = None

    def _get_coordinates(self) -> tuple[str, float, float]:
        meta, _, _, _ = model.load_area()
        lat, lon = meta["center"]
        return meta.get("area_name", c.AREA_NAME), float(lat), float(lon)

    def fetch_provider_snapshot(self, now: datetime | None = None) -> dict[str, Any]:
        area_name, lat, lon = self._get_coordinates()
        url = build_open_meteo_url(lat, lon)
        timeout_s = weather_timeout_seconds()
        max_retries = weather_max_retries()
        last_exc: Exception | None = None
        for attempt in range(max_retries + 1):
            try:
                payload = _fetch_open_meteo_http(url, timeout_s=timeout_s)
                snap = parse_open_meteo_payload(
                    payload,
                    requested_lat=lat,
                    requested_lon=lon,
                    retrieved_at=now or now_ist(),
                    reference_time=now or now_ist(),
                )
                snap["location"] = area_name
                return snap
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError, RuntimeError) as exc:
                last_exc = exc
                if attempt < max_retries:
                    time.sleep(0.4 * (2 ** attempt))
        raise RuntimeError(f"Open-Meteo request failed after {max_retries + 1} attempt(s): {last_exc}") from last_exc

    def get_snapshot(self, force_refresh: bool = False, now: datetime | None = None) -> dict[str, Any]:
        ttl = weather_cache_ttl_seconds()
        with self._lock:
            age_s = time.monotonic() - self._cache_epoch if self._cache is not None else float("inf")
            if not force_refresh and self._cache is not None and age_s < ttl:
                cached = dict(self._cache)
                cached["cache_status"] = "hit"
                cached["is_stale"] = False
                cached["cache_age_seconds"] = round(age_s, 1)
                return cached

            try:
                snap = self.fetch_provider_snapshot(now=now)
                self._cache = snap
                self._cache_epoch = time.monotonic()
                self._last_error = None
                out = dict(snap)
                out["cache_status"] = "fresh"
                out["is_stale"] = False
                out["cache_age_seconds"] = 0.0
                return out
            except Exception as exc:
                self._last_error = str(exc)
                if self._cache is not None:
                    stale = dict(self._cache)
                    stale["cache_status"] = "stale_fallback"
                    stale["is_stale"] = True
                    stale["cache_age_seconds"] = round(age_s, 1)
                    stale["warnings"] = list(stale.get("warnings", [])) + [
                        f"Weather provider unavailable ({exc}); serving last valid cached data."
                    ]
                    stale["last_error"] = str(exc)
                    return stale

                area_name, lat, lon = self._get_coordinates()
                return {
                    "status": "unavailable",
                    "location": area_name,
                    "provider": "Open-Meteo",
                    "provider_url": c.WEATHER_API_BASE_URL,
                    "data_type": "unavailable",
                    "timezone": c.TIMEZONE_NAME,
                    "requested_coordinates": {"latitude": lat, "longitude": lon},
                    "provider_grid_coordinates": None,
                    "retrieved_at": None,
                    "valid_at": None,
                    "cache_status": "miss",
                    "is_stale": True,
                    "cache_age_seconds": None,
                    "last_error": str(exc),
                    "warnings": [f"Weather data unavailable: {exc}"],
                    "current": None,
                    "history": {
                        "status": "unavailable",
                        "is_complete": False,
                        "lookback_hours_requested": c.RAINFALL_HISTORY_HOURS,
                        "interval_count": 0,
                        "expected_interval_count": (c.RAINFALL_HISTORY_HOURS * 60) // c.FORECAST_STEP_MINUTES,
                        "total_precipitation_mm": None,
                        "temporal_resolution": None,
                        "data_type": "unavailable",
                        "intervals": [],
                    },
                    "forecast": {
                        "status": "unavailable",
                        "is_complete": False,
                        "horizon_hours_requested": c.FORECAST_HOURS,
                        "interval_count": 0,
                        "expected_interval_count": (c.FORECAST_HOURS * 60) // c.FORECAST_STEP_MINUTES,
                        "total_precipitation_mm": None,
                        "max_intensity_mm_h": None,
                        "max_precipitation_probability_pct": None,
                        "temporal_resolution": None,
                        "window_start": None,
                        "window_end": None,
                        "data_type": "unavailable",
                        "intervals": [],
                    },
                }


_SERVICE = WeatherService()


def get_weather_snapshot(force_refresh: bool = False, now: datetime | None = None) -> dict[str, Any]:
    return _SERVICE.get_snapshot(force_refresh=force_refresh, now=now)


def clear_cache() -> None:
    _SERVICE.clear_cache()


def get_current_weather(force_refresh: bool = False) -> dict[str, Any]:
    snap = get_weather_snapshot(force_refresh=force_refresh)
    cur = snap.get("current") or {}
    return {
        "status": snap["status"],
        "location": snap.get("location", c.AREA_NAME),
        "requested_coordinates": snap.get("requested_coordinates"),
        "provider_grid_coordinates": snap.get("provider_grid_coordinates"),
        "provider": snap.get("provider"),
        "data_type": cur.get("data_type", snap.get("data_type")),
        "temperature_c": cur.get("temperature_c"),
        "relative_humidity_pct": cur.get("relative_humidity_pct"),
        "wind_speed_kmh": cur.get("wind_speed_kmh"),
        "cloud_cover_pct": cur.get("cloud_cover_pct"),
        "surface_pressure_hpa": cur.get("surface_pressure_hpa"),
        "weather_code": cur.get("weather_code"),
        "weather_description": cur.get("weather_description"),
        "weather_icon": cur.get("weather_icon"),
        "precipitation_mm": cur.get("precipitation_mm"),
        "rain_mm": cur.get("rain_mm"),
        "interval_seconds": cur.get("interval_seconds"),
        "interval_minutes": cur.get("interval_minutes"),
        "rainfall_intensity_mm_h": cur.get("rainfall_intensity_mm_h"),
        "units": cur.get("units"),
        "valid_timestamp": snap.get("valid_at"),
        "retrieved_at": snap.get("retrieved_at"),
        "cache_status": snap.get("cache_status"),
        "is_stale": snap.get("is_stale"),
        "cache_age_seconds": snap.get("cache_age_seconds"),
        "refresh_interval_minutes": weather_refresh_minutes(),
        "warnings": snap.get("warnings", []),
        "last_error": snap.get("last_error"),
    }


def get_weather_history(force_refresh: bool = False) -> dict[str, Any]:
    snap = get_weather_snapshot(force_refresh=force_refresh)
    hist = snap.get("history") or {}
    return {
        "status": hist.get("status", "unavailable"),
        "location": snap.get("location", c.AREA_NAME),
        "provider": snap.get("provider"),
        "timezone": snap.get("timezone", c.TIMEZONE_NAME),
        "retrieved_at": snap.get("retrieved_at"),
        "cache_status": snap.get("cache_status"),
        "is_stale": snap.get("is_stale"),
        "data_type": hist.get("data_type"),
        "temporal_resolution": hist.get("temporal_resolution"),
        "is_complete": hist.get("is_complete", False),
        "lookback_hours_requested": hist.get("lookback_hours_requested", c.RAINFALL_HISTORY_HOURS),
        "interval_count": hist.get("interval_count", 0),
        "expected_interval_count": hist.get("expected_interval_count", 24),
        "total_precipitation_mm": hist.get("total_precipitation_mm"),
        "intervals": hist.get("intervals", []),
        "warnings": snap.get("warnings", []),
    }


def get_weather_forecast(force_refresh: bool = False) -> dict[str, Any]:
    snap = get_weather_snapshot(force_refresh=force_refresh)
    fc = snap.get("forecast") or {}
    return {
        "status": fc.get("status", "unavailable"),
        "location": snap.get("location", c.AREA_NAME),
        "provider": snap.get("provider"),
        "timezone": snap.get("timezone", c.TIMEZONE_NAME),
        "retrieved_at": snap.get("retrieved_at"),
        "cache_status": snap.get("cache_status"),
        "is_stale": snap.get("is_stale"),
        "data_type": fc.get("data_type"),
        "temporal_resolution": fc.get("temporal_resolution"),
        "is_complete": fc.get("is_complete", False),
        "horizon_hours_requested": fc.get("horizon_hours_requested", c.FORECAST_HOURS),
        "interval_count": fc.get("interval_count", 0),
        "expected_interval_count": fc.get("expected_interval_count", 12),
        "total_precipitation_mm": fc.get("total_precipitation_mm"),
        "max_intensity_mm_h": fc.get("max_intensity_mm_h"),
        "max_precipitation_probability_pct": fc.get("max_precipitation_probability_pct"),
        "window_start": fc.get("window_start"),
        "window_end": fc.get("window_end"),
        "intervals": fc.get("intervals", []),
        "warnings": snap.get("warnings", []),
    }
