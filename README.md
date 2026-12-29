# FloodTwin AI (Webathon 3.0, PS22)

Interactive 3D urban flood digital twin for **Hindmata, Dadar East, Mumbai** (`19.009285, 72.841870`), built with **FastAPI + PySWMM** on the backend and **React + MapLibre GL** on the frontend.

> **Assumed Data Notice:** Real road geometry and street names come from OpenStreetMap (`backend/data/area.geojson`), and the Mumbai tide datum offset (`MSL = CD - 2.50 m`) comes from Survey of India / PSMSL Apollo Bandar. **Terrain elevations (assumed downhill slope) and stormwater drain network geometry are ASSUMED** in `backend/config.py` (Google Earth Engine `COPERNICUS/DEM/GLO30` is not signed in). **BMC's holding tanks and dewatering pumps (e.g., at Hindmata) are not modelled.**

## Hydraulic Design & Severity Metric
- **Full-duration rainfall:** Both **Manual** (2 h rain + 2 h drain-out) and **Forecast** (3 h Open-Meteo/sample rain + 2 h drain-out) supply 15-minute rainfall steps to EPA SWMM `DYNWAVE`, so constant rain matches identically between both modes.
- **Drain sizing (Rational Method + Manning's Equation):** Pipe diameters—including the outfall—are computed from each pipe's accumulated upstream catchment area (`48 × 2.1 ha = 100.8 ha` total at the outfall) using **50 mm/h** design rainfall intensity from the **BRIMSTOWAD** (*Brihanmumbai Storm Water Disposal System*, MCGM/BMC) master plan (upgraded from legacy `25 mm/h`), `C = 0.90`, `n = 0.013`, and minimum `0.45 m` diameter (rounded up to `0.05 m` steps: `0.45 m`–`2.15 m` roads, **`2.45 m`** outfall).
- **Comparable severity metric:** Roads are classified by **flood volume per meter of road length (`m³/m`)** so short and long roads compare fairly (equivalent to average ponding depth on an assumed `10 m` wide road):
  - **Low:** `< 0.5 m³/m` (`< 5 cm`)
  - **Moderate:** `0.5 – 1.5 m³/m` (`5 – 15 cm`)
  - **High:** `1.5 – 3.0 m³/m` (`15 – 30 cm`)
  - **Severe:** `≥ 3.0 m³/m` (`≥ 30 cm`)

## Run the backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate        # Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --port 8000
```

## Run the frontend (second terminal)
```powershell
cd frontend
npm install
npm run dev                     # open http://localhost:5173
```

## Retrain the ML surrogate
The app includes a pre-trained Random Forest surrogate (`backend/data/surrogate.joblib`, `15.46 MB`) for instant slider estimates in Manual mode while SWMM runs. To retrain it from 2,000 SWMM runs:
```powershell
cd backend
.\.venv\Scripts\python.exe train_surrogate.py
```
*(The app still works using SWMM if `surrogate.joblib` is absent.)*

### Surrogate Test Errors (`backend/data/surrogate_metrics.json`)
Evaluated on a 20% held-out test set (400 of 2,000 SWMM runs; 1,600 training samples):

| Model | Total Flood MAE | Total R² | Per-Junction MAE | Per-Junction R² |
|---|---:|---:|---:|---:|
| **Random Forest** | **1,471.69 m³** | **0.9992** | **35.35 m³** | **0.9984** |
| Nearest-Neighbour (`k=3`) | 4,918.19 m³ | 0.9930 | 111.16 m³ | 0.9905 |

Worst-case total flood error on the test set: `13,152.3 m³` (`rain=138, tide=1.84, blockage=0`, actual `159,123.2 m³`, predicted `172,275.5 m³`).

## Tests & Build
```powershell
cd backend && pytest -v
cd frontend && npm run build
```
