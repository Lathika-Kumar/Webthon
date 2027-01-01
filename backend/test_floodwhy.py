from concurrent.futures import ProcessPoolExecutor

from forecast import run_forecast, simulate_forecast
from main import get_places
from model import simulate


def _run_sim_pair(args):
    rain, tide, blockage = args
    # Clear lru_cache so each call genuinely executes SWMM inside its own temp dir
    simulate.cache_clear()
    res = simulate(rain, tide, blockage)
    return res["total"], {r["id"]: r["volume"] for r in res["roads"]}


def test_vulnerable_places_endpoint():
    data = get_places()
    assert data["type"] == "FeatureCollection"
    features = data["features"]
    assert len(features) >= 1
    counts = {}
    for f in features:
        props = f["properties"]
        cat = props["category"]
        assert cat in {"hospital", "school", "elder_home"}
        assert props["name"]
        assert "OpenStreetMap" in props["source"]
        coords = f["geometry"]["coordinates"]
        assert len(coords) == 2
        counts[cat] = counts.get(cat, 0) + 1
    assert counts.get("hospital", 0) > 0
    assert counts.get("school", 0) > 0


def test_repair_ranking_cost_assumed():
    res = simulate(90, 2, 80)
    ranking = res.get("repair_ranking")
    assert ranking is not None
    assert len(ranking) >= 1
    values = [r["m3_per_1000_inr"] for r in ranking]
    assert values == sorted(values, reverse=True)
    for r in ranking:
        assert r["cost_status"] == "assumed"
        assert r["assumed_cost_inr"] > 0
        assert r["length_m"] > 0
        assert "saved" in r


def test_concurrent_simulations_match_single_run():
    case_a = (60, 2.0, 20)
    case_b = (120, 2.0, 80)

    # Single-run reference results
    ref_a_total, ref_a_vols = _run_sim_pair(case_a)
    ref_b_total, ref_b_vols = _run_sim_pair(case_b)
    assert ref_a_total != ref_b_total

    # Run both simultaneously in separate processes (true concurrent temp-dir test)
    with ProcessPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(_run_sim_pair, case_a)
        fut_b = pool.submit(_run_sim_pair, case_b)
        conc_a_total, conc_a_vols = fut_a.result()
        conc_b_total, conc_b_vols = fut_b.result()

    assert conc_a_total == ref_a_total
    assert conc_b_total == ref_b_total
    assert conc_a_vols == ref_a_vols
    assert conc_b_vols == ref_b_vols


def test_stagnant_roads_sample_forecast():
    res = run_forecast(use_sample=True)
    stagnant = res.get("stagnant_roads")
    assert isinstance(stagnant, list)
    for s in stagnant:
        assert s["label"] == "Possible stagnant water (model estimate)"
        assert s["recovery_intervals_total"] > 0
        assert "recovery_intervals_wet" in s
        assert "center" in s and len(s["center"]) == 2


def test_stagnant_water_flag_triggers_on_heavy_blocked_storm():
    # Extreme 3-hour storm at 150 mm/h with 100% blocked drains should keep junctions
    # overflowing into the 2-hour zero-rain recovery tail and trigger the stagnant flag.
    rain_data = {
        "source": "synthetic_test",
        "label": "Synthetic extreme storm test",
        "note": "Unit test only",
        "status": "ok",
        "step_minutes": 15,
        "times": [f"{(i * 15) // 60:02d}:{(i * 15) % 60:02d}" for i in range(12)],
        "timestamps": [],
        "rain_mm_h": [150.0] * 12,
        "probabilities": [100] * 12,
        "temporal_resolution": "minutely_15",
        "history_intervals": [],
        "history_meta": {
            "status": "empty",
            "interval_count": 0,
            "is_complete": False,
            "initialization_method": "dry_start_no_history",
        },
    }
    res = simulate_forecast(rain_data=rain_data, tide_cd=5.0, blockage=100)
    stagnant = res["stagnant_roads"]
    assert len(stagnant) > 0, "Expected stagnant_roads to flag slow-draining roads under 150 mm/h + 100% blockage"
    first = stagnant[0]
    assert first["label"] == "Possible stagnant water (model estimate)"
    assert first["recovery_intervals_wet"] > 0
    assert first["recovery_intervals_total"] == 8
