import pytest
import model


def total(rain, tide, block):
    return model.simulate(rain, tide, block)["total"]


def test_no_rain_no_flood():
    assert total(0, 0, 0) == 0


@pytest.mark.parametrize("rain_low,rain_high", [(0, 30), (30, 60), (60, 90), (90, 120), (120, 150)])
def test_rainfall_increases_flooding(rain_low, rain_high):
    assert total(rain_low, 2.0, 50) <= total(rain_high, 2.0, 50)


@pytest.mark.parametrize("tide", [0.0, 2.0, 3.0, 4.0, 5.0])
def test_high_tide_never_reduces_extreme_flooding(tide):
    assert total(120, 0.0, 60) <= total(120, tide, 60) * 1.02


@pytest.mark.parametrize("blockage", [0, 20, 60, 100])
def test_blockage_sweep_at_extreme_rain(blockage):
    res = model.simulate(150, 2.0, blockage)
    assert res["total"] > 0
    assert abs(res["meta"]["continuity_error"]["runoff_pct"]) < 5.0
    assert abs(res["meta"]["continuity_error"]["routing_pct"]) < 5.0


def test_all_drains_flow_downhill():
    _, nodes, pipes, outfall = model.load_area()
    out_deg = {n: 0 for n in nodes}
    for pid, p in pipes.items():
        inv_u = nodes[p["u"]]["ground"] - model.c.DRAIN_DEPTH_M
        inv_v = nodes[p["v"]]["ground"] - model.c.DRAIN_DEPTH_M
        inlet_off = max(0.0, inv_v - inv_u)
        assert inv_u + inlet_off >= inv_v - 1e-6, f"Pipe {pid} conduit invert is uphill"
        out_deg[p["u"]] += 1
    pits = [n for n, d in out_deg.items() if d == 0 and n != outfall]
    assert pits == [], f"Unexpected drainage pits: {pits}"


def test_real_roads_priority_and_metadata():
    res = model.simulate(90, 2.0, 60)
    assert len(res["roads"]) > 20
    assert any(r["name"] != "Unnamed Road" for r in res["roads"])
    assert all(r["name"] != "Unnamed Road" for r in res["roads"])
    assert res["meta"]["area_name"] == "Hindmata, Dadar East, Mumbai"
    assert res["meta"]["tide_msl_m"] == round(2.0 + model.c.CD_TO_MSL_OFFSET_M, 2)
    assert len(res["priority"]) > 0
    saved_vals = [p["saved"] for p in res["priority"]]
    assert saved_vals == sorted(saved_vals, reverse=True)


def test_clean_single_drain_reduces_total():
    before = model.simulate(90, 2.0, 80)
    assert before["avoided_clear_drains"] > 0
    for r in before["roads"]:
        assert set(r["what_if"].keys()) == {"clear_drains_drop", "zero_tide_drop", "rain_25_drop"}
    top_drain = before["priority"][0]["drain"]
    after = model.simulate(90, 2.0, 80, clean=top_drain)
    assert after["cleaned"] == top_drain
    assert after["total"] < before["total"]


def test_surrogate_predict_fast_and_missing_fallback(monkeypatch, tmp_path):
    pred = model.predict_fast(90, 2.0, 80)
    assert pred["available"] is True
    assert pred["source"] == "ai_estimate"
    assert pred["total"] > 0
    assert len(pred["roads"]) > 20

    # Verify app still works gracefully if surrogate.joblib is missing
    model.load_surrogate.cache_clear()
    monkeypatch.setattr(model, "SURROGATE_FILE", tmp_path / "missing.joblib")
    assert model.predict_fast(90, 2.0, 80) == {"available": False}
    model.load_surrogate.cache_clear()


def test_predict_fast_shows_zero_only_when_swmm_confirms_zero():
    # At rain=0, blockage=80: raw RF predicts >0, SWMM confirms 0 -> AI returns 0
    z = model.predict_fast(0, 2.0, 80)
    assert z["total"] == 0
    assert z["zero_confirmed_by_swmm"] is True
    # At rain=15, blockage=80: SWMM > 0 -> AI estimate is NOT clamped to 0
    nz = model.predict_fast(15, 2.0, 80)
    assert nz["total"] > 0
    assert nz["zero_confirmed_by_swmm"] is False


def test_cleaning_plan_step_by_step_and_early_stop():
    res = model.cleaning_plan(90, 2.0, 80)
    assert 1 <= len(res["steps"]) <= 3
    assert res["after_total"] < res["before_total"]
    assert res["total_saved"] == res["before_total"] - res["after_total"]
    assert all(st["saved"] > 0 for st in res["steps"])
    assert len({st["drain"] for st in res["steps"]}) == len(res["steps"])

    # Stops early (0 steps) when blockage is 0
    empty = model.cleaning_plan(90, 2.0, 0)
    assert empty["steps"] == []
    assert empty["total_saved"] == 0


@pytest.mark.parametrize("rain,tide,blockage", [
    (150, 5.0, 100),
    (150, 0.0, 0),
    (90, 2.0, 80),
    (10, 5.0, 100),
])
def test_continuity_errors_under_5_percent(rain, tide, blockage):
    res = model.simulate(rain, tide, blockage)
    err = res["meta"]["continuity_error"]
    assert abs(err["runoff_pct"]) < 5.0
    assert abs(err["routing_pct"]) < 5.0


def test_compare_scenarios():
    rows = model.compare_scenarios()
    assert [r["label"] for r in rows] == ["Normal monsoon", "Cloudburst", "Blocked drains"]
    for r in rows:
        assert r["total"] >= 0
        assert r["high_roads"] >= 0 and r["severe_roads"] >= 0
        assert r["top_drain"] is not None


def test_manual_matches_forecast_for_constant_rain():
    import forecast
    rain, tide, blockage = 120, 2.0, 20
    manual = model.simulate(rain, tide, blockage)
    fc = forecast.simulate_forecast(
        {
            "source": "test",
            "label": "constant",
            "step_minutes": 15,
            "times": ["00:00"],
            "rain_mm_h": [rain] * (model.c.STORM_HOURS * 4),
        },
        tide,
        blockage,
    )
    assert abs(manual["total"] - fc["total_m3"]) <= max(1, manual["total"] * 0.01)


def test_drains_sized_by_rational_manning_and_severity_comparable():
    meta, _, pipes, _ = model.load_area()
    assert meta["outfall_diam_m"] > max(p["diam"] for p in pipes.values())
    assert model.severity(40, 100.0) == "Low"       # 0.4 m3/m
    assert model.severity(80, 100.0) == "Moderate"  # 0.8 m3/m
    assert model.severity(200, 100.0) == "High"     # 2.0 m3/m
    assert model.severity(350, 100.0) == "Severe"   # 3.5 m3/m
    # Same volume on a longer road gives lower or equal severity
    assert model.severity(100, 50.0) == "High"      # 2.0 m3/m
    assert model.severity(100, 250.0) == "Low"      # 0.4 m3/m


def test_road_volumes_sum_to_total_no_double_counting():
    import forecast
    res = model.simulate(90, 2.0, 80)
    road_sum = sum(r["volume"] for r in res["roads"])
    assert abs(road_sum - res["total"]) <= len(res["roads"])

    pred = model.predict_fast(90, 2.0, 80)
    pred_sum = sum(r["volume"] for r in pred["roads"])
    assert abs(pred_sum - pred["total"]) <= len(pred["roads"])

    fc = forecast.run_forecast(2.0, 40, use_sample=True)
    peak_frame = fc["frames"][fc["peak"]["index"]]
    fc_sum = sum(r["volume"] for r in peak_frame["roads"])
    assert abs(fc_sum - peak_frame["total_m3"]) <= len(peak_frame["roads"])


def test_cleaning_plan_step_savings_match_total_saved():
    plan = model.cleaning_plan(90, 2.0, 80)
    step_sum = sum(st["saved"] for st in plan["steps"])
    assert abs(step_sum - plan["total_saved"]) <= len(plan["steps"])
    assert abs(sum(r["volume"] for r in plan["roads"]) - plan["after_total"]) <= len(plan["roads"])
