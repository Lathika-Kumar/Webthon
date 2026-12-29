# FloodTwin AI (Webathon 3.0, PS22)

Interactive 3D urban flood digital twin for **Hindmata, Dadar East, Mumbai** (`19.009285, 72.841870`), built with **FastAPI + PySWMM** on the backend and **React + MapLibre GL** on the frontend.

> **Data & Assumptions Notice:**
> - **Roads (real):** OpenStreetMap via OSMnx (`backend/data/area.geojson`, 48 junctions, 66 road segments).
> - **Terrain elevation (real, buildings/trees removed):** **FABDEM** (`projects/sat-io/open-datasets/FABDEM`, `6.23 m`–`12.00 m MSL`, mean `8.23 m`). **Licence:** [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) (non-commercial, ShareAlike). **Citation:** Hawker, L. et al. (2022), *"A 30m global map of elevation with forests and buildings removed,"* *Environmental Research Letters*, DOI: `10.1088/1748-9326/ac4d4f`.
> - **Tide datum (real reference):** Survey of India / PSMSL Apollo Bandar (`MSL = CD - 2.50 m`).
> - **Stormwater drains (assumed):** Pipe diameters, depths (`DRAIN_DEPTH_M = 3.0 m`), catchments (`2.1 ha/junction`), imperviousness (`90%`), and outfall invert are **ASSUMED** in `backend/config.py`. **BMC's holding tanks and dewatering pumps (e.g., at Hindmata) are not modelled.**

## Hydraulic Design & Severity Metric
- **Full-duration rainfall:** Both **Manual** (2 h rain + 2 h drain-out) and **Forecast** (3 h Open-Meteo/sample rain + 2 h drain-out) supply 15-minute rainfall steps to EPA SWMM `DYNWAVE`, so constant rain matches identically between both modes.
- **Downhill routing & drain sizing:** Pipes are oriented by network distance to outfall `N44` (**0 trapped pits**; non-negative conduit slopes enforced via SWMM `inlet_off`). Pipe diameters—including the outfall—are computed via the **Rational Method + Manning's Equation** using **50 mm/h** design rainfall intensity from the **BRIMSTOWAD** (*Brihanmumbai Storm Water Disposal System*, MCGM/BMC) master plan (upgraded from legacy `25 mm/h`), `C = 0.90`, `n = 0.013`, and minimum `0.45 m` diameter (outfall **`2.45 m`** for `100.8 ha`).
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
The app includes a pre-trained Random Forest surrogate (`backend/data/surrogate.joblib`, `14.38 MB`) for instant slider estimates in Manual mode while SWMM runs. To retrain it from 2,000 SWMM runs:
```powershell
cd backend
.\.venv\Scripts\python.exe train_surrogate.py
```
*(The app still works using SWMM if `surrogate.joblib` is absent.)*

### Surrogate Test Errors (`backend/data/surrogate_metrics.json`)
Evaluated on a 20% held-out test set (400 of 2,000 SWMM runs; 1,600 training samples):

| Model | Total Flood MAE | Total R² | Per-Junction MAE | Per-Junction R² |
|---|---:|---:|---:|---:|
| **Random Forest** | **1,431.0 m³** | **0.9993** | **40.4 m³** | **0.9979** |
| Nearest-Neighbour (`k=3`) | 4,905.97 m³ | 0.9932 | 130.53 m³ | 0.9860 |

Worst-case total flood error on the test set: `14,341.9 m³` (`rain=150, tide=1.14, blockage=7`, actual `191,361.1 m³`, predicted `177,019.2 m³`).

## Tests & Build
```powershell
cd backend && pytest -v
cd frontend && npm run build
```
