from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
import drains
import forecast
import live
import model
import tide as tide_svc
import weather

app = FastAPI(title="FloodTwin AI")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["GET"])


# ---- Existing What-If / Manual endpoints (preserved) ----

@app.get("/api/simulate")
def simulate(rain: int = Query(60, ge=0, le=150),
             tide: float = Query(2.0, ge=0, le=5),
             blockage: int = Query(20, ge=0, le=100),
             clean: str | None = Query(None)):
    return model.simulate(rain, tide, blockage, clean)


@app.get("/api/predict")
def predict(rain: int = Query(60, ge=0, le=150),
            tide: float = Query(2.0, ge=0, le=5),
            blockage: int = Query(20, ge=0, le=100)):
    return model.predict_fast(rain, tide, blockage)


@app.get("/api/plan")
def plan(rain: int = Query(60, ge=0, le=150),
         tide: float = Query(2.0, ge=0, le=5),
         blockage: int = Query(20, ge=0, le=100)):
    return model.cleaning_plan(rain, tide, blockage)


@app.get("/api/compare")
def compare():
    return model.compare_scenarios()


# ---- Phase 3 Live Weather, Tide, Drains, Live Monitoring & Forecast endpoints ----

@app.get("/api/weather/current")
def weather_current(refresh: bool = Query(False)):
    return weather.get_current_weather(force_refresh=refresh)


@app.get("/api/weather/history")
def weather_history(refresh: bool = Query(False)):
    return weather.get_weather_history(force_refresh=refresh)


@app.get("/api/weather/forecast")
def weather_forecast(refresh: bool = Query(False)):
    return weather.get_weather_forecast(force_refresh=refresh)


@app.get("/api/tide")
def get_tide():
    return tide_svc.get_tide_info()


@app.get("/api/drains")
def get_drains():
    return drains.load_drain_conditions()


@app.get("/api/places")
def get_places():
    import json
    from pathlib import Path
    p = Path(__file__).parent / "data" / "vulnerable_places.geojson"
    if not p.exists():
        return {"type": "FeatureCollection", "metadata": {"total": 0, "counts": {}}, "features": []}
    return json.loads(p.read_text(encoding="utf-8"))


@app.get("/api/live")
def get_live(refresh: bool = Query(False)):
    return live.get_live_status(force_refresh=refresh)


@app.get("/api/forecast")
def get_forecast(tide: float | None = Query(None, ge=0, le=5),
                 blockage: int | None = Query(None, ge=0, le=100),
                 sample: bool = Query(False),
                 refresh: bool = Query(False)):
    return forecast.run_forecast(tide, blockage, use_sample=sample, force_refresh=refresh)
