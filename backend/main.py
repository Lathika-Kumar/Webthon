import mimetypes
import os
import threading
from pathlib import Path

mimetypes.add_type("application/javascript", ".mjs")
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import drains
import forecast
import live
import model
import tide as tide_svc
import weather

app = FastAPI(title="FloodWhy 360")
_origins = [
    o.strip()
    for o in os.environ.get("ALLOWED_ORIGINS", "http://localhost:5173").split(",")
    if o.strip()
]
app.add_middleware(CORSMiddleware, allow_origins=_origins, allow_methods=["GET"])


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


def _warm_presets() -> None:
    """Pre-warm the Random Forest surrogate and 3 preset scenarios in background."""
    try:
        model.load_surrogate()
        for rain, tide, blockage in ((60, 2.0, 20), (120, 2.0, 20), (90, 2.0, 80)):
            model.simulate(rain, tide, blockage)
    except Exception:
        pass


@app.on_event("startup")
def _start_warmup() -> None:
    threading.Thread(target=_warm_presets, daemon=True).start()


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


# Serve built React frontend in production (when frontend/dist exists)
_DIST_DIR = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if _DIST_DIR.exists():
    _assets = _DIST_DIR / "assets"
    if _assets.exists():
        app.mount("/assets", StaticFiles(directory=str(_assets)), name="assets")

    @app.get("/")
    def serve_index():
        return FileResponse(_DIST_DIR / "index.html")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        candidate = _DIST_DIR / full_path
        if full_path and candidate.is_file() and _DIST_DIR in candidate.resolve().parents:
            return FileResponse(candidate)
        return FileResponse(_DIST_DIR / "index.html")
