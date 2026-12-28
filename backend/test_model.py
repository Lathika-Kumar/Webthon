import model

def total(rain, tide, block):
    return model.simulate(rain, tide, block)["total"]

def test_no_rain_no_flood():
    assert total(0, 0, 0) == 0

def test_more_rain_more_flood():
    assert total(60, 2, 50) <= total(90, 2, 50) <= total(120, 2, 50)
    assert total(120, 2, 50) > 0

def test_tide_and_blockage_never_help():
    assert total(100, 0, 50) <= total(100, 4, 50) * 1.02
    assert total(100, 2, 0) <= total(100, 2, 90) * 1.02
