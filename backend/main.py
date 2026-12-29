from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
import forecast
import model

app = FastAPI(title="FloodTwin AI")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["GET"])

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


@app.get("/api/forecast")
def get_forecast(tide: float = Query(2.0, ge=0, le=5),
                 blockage: int = Query(20, ge=0, le=100),
                 sample: bool = Query(False)):
    return forecast.run_forecast(tide, blockage, use_sample=sample)
