from datetime import datetime
from zoneinfo import ZoneInfo
import forecast
import weather

IST = ZoneInfo("Asia/Kolkata")


def test_sample_forecast_json_and_labels():
    s = forecast.load_sample_forecast()
    assert s["source"] == "sample"
    assert "synthetic" in s["label"].lower() or "sample" in s["label"].lower()
    assert len(s["rain_mm_h"]) == forecast.RAIN_STEPS
    assert len(s["times"]) == forecast.RAIN_STEPS
    assert "detected" not in s["label"].lower()
    assert "live sensor" not in s["label"].lower()


def test_parse_open_meteo_minutely_15_offline():
    ref = datetime(2026, 7, 1, 9, 45, tzinfo=IST)
    payload = {
        "current": {"time": "2026-07-01T09:45", "interval": 900, "precipitation": 0.0},
        "minutely_15": {
            "time": [f"2026-07-01T{10 + (i * 15) // 60:02d}:{(i * 15) % 60:02d}" for i in range(12)],
            "precipitation": [0.5, 1.0, 2.5, 5.0, 10.0, 8.0, 4.0, 2.0, 1.0, 0.5, 0.0, 0.0],
        },
    }
    parsed = forecast.parse_open_meteo(payload, reference_time=ref)
    assert parsed["source"] == "open_meteo"
    assert len(parsed["rain_mm_h"]) == 12
    assert parsed["rain_mm_h"][4] == 40.0
    assert parsed["rain_mm_h"][0] == 2.0


def test_parse_open_meteo_hourly_fallback_offline():
    ref = datetime(2026, 7, 1, 13, 45, tzinfo=IST)
    payload = {
        "current": {"time": "2026-07-01T13:45", "interval": 3600, "precipitation": 0.0},
        "hourly": {
            "time": ["2026-07-01T14:00", "2026-07-01T15:00", "2026-07-01T16:00"],
            "precipitation": [20.0, 60.0, 10.0],
        },
    }
    parsed = forecast.parse_open_meteo(payload, reference_time=ref)
    assert parsed["source"] == "open_meteo"
    assert parsed["rain_mm_h"][:4] == [20.0, 20.0, 20.0, 20.0]
    assert parsed["rain_mm_h"][4:8] == [60.0, 60.0, 60.0, 60.0]
    assert parsed["rain_mm_h"][8:12] == [10.0, 10.0, 10.0, 10.0]


def test_live_fetch_failure_never_uses_invented_sample(monkeypatch):
    weather.clear_cache()

    def boom(*args, **kwargs):
        raise RuntimeError("offline")

    monkeypatch.setattr(weather, "_fetch_open_meteo_http", boom)
    res = forecast.run_forecast(use_sample=False, force_refresh=True)
    assert res["status"] == "unavailable"
    assert res["frames"] == []
    assert res["source"] != "sample"
    weather.clear_cache()


def test_simulate_forecast_peak_and_drain_out():
    res = forecast.run_forecast(tide_cd=2.0, blockage=40, use_sample=True)
    assert res["source"] == "sample"
    assert len(res["frames"]) == forecast.TOTAL_STEPS
    assert res["rain_hours"] == 3.0
    assert res["drain_hours"] == 2
    assert res["peak"]["total_m3"] == max(f["total_m3"] for f in res["frames"])
    assert res["peak"]["total_m3"] > 0
    assert res["frames"][-1]["is_drain_tail"] is True
    assert res["frames"][-1]["total_m3"] < res["peak"]["total_m3"] * 0.05
    err = res["meta"]["continuity_error"]
    assert abs(err["runoff_pct"]) < 5.0
    assert abs(err["routing_pct"]) < 5.0


def test_complete_dry_weather_zero_overflow():
    dry_fc = {
        "source": "open_meteo",
        "label": "Dry",
        "step_minutes": 15,
        "times": ["10:00"],
        "timestamps": ["2026-07-01T10:00:00+05:30"],
        "rain_mm_h": [0.0] * 12,
    }
    res = forecast.simulate_forecast(dry_fc, tide_cd=2.0, blockage=20)
    assert res["total_m3"] == 0
    assert res["has_overflow"] is False
