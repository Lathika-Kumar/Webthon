"""Unit tests for weather unit conversions, timestamp alignment, caching, tide, drains, and live simulation."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest

import drains
import forecast
import live
import tide
import weather


def _make_m15_series(start_dt: datetime, count: int, value_fn) -> tuple[list[str], list[float]]:
    times = [(start_dt + timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M") for i in range(count)]
    values = [value_fn(i) for i in range(count)]
    return times, values


# ---------------------------------------------------------------------------
# Rain unit conversion tests
# ---------------------------------------------------------------------------

def test_precip_15min_to_mm_h():
    assert weather.precip_to_intensity_mm_h(2.0, 15) == pytest.approx(8.0)
    assert weather.precip_to_intensity_mm_h(0.0, 15) == 0.0
    assert weather.precip_to_intensity_mm_h(None, 15) is None


def test_precip_hourly_and_seconds_to_mm_h():
    assert weather.precip_to_intensity_mm_h(8.0, 60) == pytest.approx(8.0)
    assert weather.precip_seconds_to_intensity_mm_h(2.0, 900) == pytest.approx(8.0)
    assert weather.precip_seconds_to_intensity_mm_h(None, 900) is None


def test_invalid_interval_or_negative_precip_raises():
    with pytest.raises(ValueError):
        weather.precip_to_intensity_mm_h(1.0, 0)
    with pytest.raises(ValueError):
        weather.precip_to_intensity_mm_h(1.0, -15)
    with pytest.raises(ValueError):
        weather.precip_to_intensity_mm_h(-2.0, 15)


def test_hourly_disaggregation_conserves_volume():
    hourly = [
        {"timestamp": "2026-07-01T14:00:00+05:30", "precipitation_mm": 12.0, "rain_mm": 12.0, "precipitation_probability_pct": 80},
        {"timestamp": "2026-07-01T15:00:00+05:30", "precipitation_mm": 4.0, "rain_mm": 4.0, "precipitation_probability_pct": 40},
    ]
    steps = weather.disaggregate_hourly_to_15min(hourly)
    assert len(steps) == 8
    total_vol = sum(s["precipitation_mm"] for s in steps)
    assert total_vol == pytest.approx(16.0)
    assert all(s["intensity_mm_h"] == pytest.approx(12.0) for s in steps[:4])
    assert all(s["intensity_mm_h"] == pytest.approx(4.0) for s in steps[4:])
    assert all(s["temporal_resolution"] == "hourly_derived" for s in steps)


# ---------------------------------------------------------------------------
# Timestamp alignment, midnight & month transitions, dedup, no silent zero pad
# ---------------------------------------------------------------------------

def test_midnight_and_month_transition_selection():
    ref = datetime(2026, 6, 30, 23, 30, tzinfo=weather.IST)
    start = datetime(2026, 6, 30, 17, 0, tzinfo=weather.IST)
    times, vals = _make_m15_series(start, 48, lambda i: 0.5)
    payload = {
        "latitude": 19.01,
        "longitude": 72.87,
        "current": {"time": "2026-06-30T23:30", "interval": 900, "precipitation": 0.5, "temperature_2m": 26.0},
        "minutely_15": {"time": times, "precipitation": vals},
    }
    parsed = weather.parse_open_meteo_payload(payload, 19.009285, 72.841870, reference_time=ref)
    fc_ts = [it["timestamp"] for it in parsed["forecast"]["intervals"]]
    assert len(fc_ts) == 12
    assert fc_ts[0].startswith("2026-06-30T23:45")
    assert fc_ts[1].startswith("2026-07-01T00:00")
    assert fc_ts[-1].startswith("2026-07-01T02:30")
    assert len(parsed["history"]["intervals"]) == 24
    assert parsed["history"]["is_complete"] is True


def test_duplicate_timestamps_removed_and_partial_forecast_not_zero_padded():
    ref = datetime(2026, 7, 1, 10, 0, tzinfo=weather.IST)
    times = [
        "2026-07-01T09:45",
        "2026-07-01T10:00",
        "2026-07-01T10:15",
        "2026-07-01T10:15",  # duplicate
        "2026-07-01T10:30",
    ]
    vals = [0.0, 0.0, 1.0, 1.0, 2.0]
    payload = {
        "current": {"time": "2026-07-01T10:00", "interval": 900, "precipitation": 0.0},
        "minutely_15": {"time": times, "precipitation": vals},
    }
    parsed = weather.parse_open_meteo_payload(payload, 19.009285, 72.841870, reference_time=ref)
    assert parsed["forecast"]["status"] == "partial"
    assert parsed["forecast"]["interval_count"] == 2
    assert any("duplicate" in w.lower() for w in parsed["warnings"])


# ---------------------------------------------------------------------------
# Caching, stale fallback, unavailable, and concurrency deduplication
# ---------------------------------------------------------------------------

def test_weather_cache_hit_stale_fallback_and_concurrency(monkeypatch):
    weather.clear_cache()
    calls = {"n": 0}
    ref = datetime(2026, 7, 1, 12, 0, tzinfo=weather.IST)
    start = datetime(2026, 7, 1, 5, 0, tzinfo=weather.IST)
    times, vals = _make_m15_series(start, 48, lambda i: 0.0)
    sample_payload = {
        "latitude": 19.01,
        "longitude": 72.87,
        "current": {"time": "2026-07-01T12:00", "interval": 900, "precipitation": 0.0, "temperature_2m": 28.0, "relative_humidity_2m": 75, "wind_speed_10m": 12.0, "cloud_cover": 40, "weather_code": 2},
        "minutely_15": {"time": times, "precipitation": vals},
    }

    def ok_fetch(url, timeout_s):
        calls["n"] += 1
        return sample_payload

    monkeypatch.setattr(weather, "_fetch_open_meteo_http", ok_fetch)

    # Concurrent requests should share one single-flight provider fetch
    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(lambda _: weather.get_weather_snapshot(force_refresh=False, now=ref), range(4)))
    assert calls["n"] == 1
    assert any(r["cache_status"] == "fresh" for r in results)
    assert any(r["cache_status"] == "hit" for r in results)

    # Provider failure with warm cache -> stale fallback
    def fail_fetch(url, timeout_s):
        raise RuntimeError("timeout")

    monkeypatch.setattr(weather, "_fetch_open_meteo_http", fail_fetch)
    stale = weather.get_weather_snapshot(force_refresh=True, now=ref)
    assert stale["status"] == "ok"
    assert stale["is_stale"] is True
    assert stale["cache_status"] == "stale_fallback"

    # Provider failure with empty cache -> explicit unavailable
    weather.clear_cache()
    unavail = weather.get_weather_snapshot(force_refresh=True, now=ref)
    assert unavail["status"] == "unavailable"
    assert unavail["current"] is None


# ---------------------------------------------------------------------------
# Tide & drain condition loader tests
# ---------------------------------------------------------------------------

def test_tide_default_assumed_fallback():
    info = tide.get_tide_info(timestamps=["2026-07-01T12:00:00+05:30"])
    assert info["availability_status"] == "assumed"
    assert info["is_assumed"] is True
    assert info["current_tide_msl_m"] == pytest.approx(info["current_tide_cd_m"] - 2.50, abs=0.01)
    assert len(info["series"]) == 1


def test_drains_conditions_loaded_from_geojson_ids():
    d = drains.load_drain_conditions()
    assert d["file_loaded"] is True
    assert d["total_drains"] == 66
    assert d["assumed_conditions"] == 66
    assert d["known_conditions"] == 0
    assert d["avg_blockage_pct"] == 20.0
    assert d["is_assumed"] is True


# ---------------------------------------------------------------------------
# Live simulation: dry weather vs recent heavy rain with zero current rain
# ---------------------------------------------------------------------------

def test_live_dry_weather_zero_overflow(monkeypatch):
    weather.clear_cache()
    ref = datetime(2026, 7, 1, 12, 0, tzinfo=weather.IST)
    start = datetime(2026, 7, 1, 6, 0, tzinfo=weather.IST)
    times, vals = _make_m15_series(start, 40, lambda i: 0.0)
    payload = {
        "latitude": 19.01,
        "longitude": 72.87,
        "current": {"time": "2026-07-01T12:00", "interval": 900, "precipitation": 0.0, "temperature_2m": 27.0, "weather_code": 0},
        "minutely_15": {"time": times, "precipitation": vals},
    }
    monkeypatch.setattr(weather, "_fetch_open_meteo_http", lambda url, timeout_s: payload)
    res = live.get_live_status(force_refresh=True)
    assert res["status"] == "ok"
    assert res["simulation"]["latest_interval_overflow_m3"] == 0
    assert res["simulation"]["cumulative_history_overflow_m3"] == 0
    assert res["simulation"]["overall_risk"] == "Low"
    assert "no modeled overflow" in res["simulation"]["empty_state_message"].lower()


def test_live_recent_heavy_rain_with_zero_current_rain(monkeypatch):
    weather.clear_cache()
    now = weather.now_ist().replace(second=0, microsecond=0)
    ref = now - timedelta(minutes=now.minute % 15)
    start = ref - timedelta(hours=6)
    # Heavy rain 25 mm/15min (100 mm/h) until 15 min before ref, then 0 mm at ref and forecast
    def rain_fn(i):
        if 18 <= i <= 23:
            return 25.0  # 100 mm/h
        return 0.0
    times, vals = _make_m15_series(start, 37, rain_fn)
    vals[24:] = [0.0] * (len(vals) - 24)
    payload = {
        "latitude": 19.01,
        "longitude": 72.87,
        "current": {"time": ref.strftime("%Y-%m-%dT%H:%M"), "interval": 900, "precipitation": 0.0, "temperature_2m": 24.0, "weather_code": 3},
        "minutely_15": {"time": times, "precipitation": vals},
    }
    monkeypatch.setattr(weather, "_fetch_open_meteo_http", lambda url, timeout_s: payload)
    res = live.get_live_status(force_refresh=True)
    assert res["status"] == "ok"
    assert res["simulation"]["cumulative_history_overflow_m3"] > 0
    assert res["simulation"]["initialization_method"] == "continuous_swmm_history_warmup"
    err = res["simulation"]["continuity_error"]
    assert abs(err["runoff_pct"]) < 5.0
    assert abs(err["routing_pct"]) < 5.0
    fc = forecast.run_forecast(tide_cd=None, blockage=None, use_sample=False, force_refresh=False)
    assert fc["status"] == "available"
    assert fc["history_cumulative_m3"] > 0
    assert len(fc["frames"]) == forecast.TOTAL_STEPS
