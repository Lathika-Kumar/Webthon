# FloodTwin AI (Webathon 3.0, PS22)

Interactive 3D urban flood digital twin for **Hindmata, Dadar East, Mumbai** (`19.009285, 72.841870`), built with **FastAPI + PySWMM** on the backend and **React + MapLibre GL** on the frontend.

> **Assumed Data Notice:** Real road geometry and street names come from OpenStreetMap (`backend/data/area.geojson`), and the Mumbai tide datum offset (`MSL = CD - 2.50 m`) comes from Survey of India / PSMSL Apollo Bandar. **Terrain elevations (assumed downhill slope) and stormwater drain parameters (pipe diameters, depths, catchments, imperviousness, and outfall invert) are ASSUMED** in `backend/config.py` (Google Earth Engine `COPERNICUS/DEM/GLO30` is not signed in). **BMC's holding tanks and dewatering pumps (e.g., at Hindmata) are not modelled.**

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
The app includes a pre-trained Random Forest surrogate (`backend/data/surrogate.joblib`, `13.63 MB`) for instant slider estimates while SWMM runs. If you want to retrain it from 2,000 SWMM runs:
```powershell
cd backend
.\.venv\Scripts\python.exe train_surrogate.py
```
*(The app still works using SWMM if `surrogate.joblib` is absent.)*

### Surrogate Test Errors (`backend/data/surrogate_metrics.json`)
Evaluated on a 20% held-out test set (400 of 2,000 SWMM runs; 1,600 training samples):

| Model | Total Flood MAE | Total R² | Per-Junction MAE | Per-Junction R² |
|---|---:|---:|---:|---:|
| **Random Forest** | **63.54 m³** | **0.9987** | **1.67 m³** | **0.9976** |
| Nearest-Neighbour (`k=3`) | 167.16 m³ | 0.9924 | 4.13 m³ | 0.9882 |

Worst-case total flood error on the test set: `528.8 m³` (`rain=117, tide=1.28, blockage=1`, actual `3130.5 m³`, predicted `3659.3 m³`).

## Tests & Build
```powershell
cd backend && pytest -v
cd frontend && npm run build
```
