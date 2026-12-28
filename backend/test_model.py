import model


def total(rain, tide, block):
    return model.simulate(rain, tide, block)["total"]


def test_no_rain_no_flood():
    assert total(0, 0, 0) == 0


def test_more_rain_more_flood():
    assert total(60, 2, 50) <= total(90, 2, 50) <= total(120, 2, 50)
    assert total(120, 2, 50) > 0


def test_tide_and_blockage_never_help():
    assert total(100, 0, 50) <= total(100, 5, 50) * 1.02
    assert total(100, 2, 0) <= total(100, 2, 90) * 1.02


def test_real_roads_and_metadata_loaded():
    res = model.simulate(90, 2.0, 60)
    assert len(res["roads"]) > 20
    assert any(r["name"] != "Unnamed Road" for r in res["roads"])
    assert "meta" in res
    assert res["meta"]["area_name"] == "Hindmata, Dadar East, Mumbai"
    assert res["meta"]["tide_msl_m"] == round(2.0 + model.c.CD_TO_MSL_OFFSET_M, 2)
