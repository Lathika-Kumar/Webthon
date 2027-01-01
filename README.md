# FloodWhy 360 (Webathon 3.0, PS22)

**Live Demo:** [https://floodwhy-360.onrender.com](https://floodwhy-360.onrender.com)  
*(Hosted on Render free tier — first load after idle may take ~30–60 seconds.)*

Interactive 3D urban flood digital twin for **Hindmata, Dadar East, Mumbai** (`19.009285, 72.841870`), built with **FastAPI + PySWMM** on the backend and **React + MapLibre GL** on the frontend.

## Three Operating Modes
1. **Live Monitoring** *(default)* — Automatically retrieves current Open-Meteo model-estimated weather, 6-hour rainfall history, tide reference, and configured drain conditions, then runs continuous PySWMM `DYNWAVE` with zero manual sliders. Auto-refreshes every 15 minutes.
2. **Forecast** — Uses strictly future 3-hour (12 × 15-min) Open-Meteo rainfall + 2-hour assumed zero-rain drainage recovery tail, with full playback (`Play/Pause/Restart/Prev/Next/Peak/1x–4x`). Flags slow-draining roads with **"Possible stagnant water (model estimate)"**. Synthetic `sample_forecast.json` is accessible **only** via the explicit **"Run Demo Monsoon Scenario"** button.
3. **What-If Simulation** — Preserves manual sliders (`rain`, `tide`, `blockage`), scenario presets, **AI Estimate** (Random Forest surrogate), **"SWMM Simulated"**, drain cleaning + Undo, **3-drain cleaning plan**, **Repair Value Ranking** (`m³/₹1,000`, cost **assumed** at ₹250/m), scenario comparison, and **"Use latest weather"** / **"Reset scenario"**.

## FloodWhy 360 Features
- **Vulnerable Places (OpenStreetMap):** Displays 17 real OSM facilities within 600 m of Hindmata (`9 hospitals`, `8 schools`, `0 elder homes` mapped in OSM) and highlights facilities within 100 m of `High`/`Severe` modeled roads.
- **Repair Value Ranking (assumed cost):** Ranks drain desilting by water volume reduced per ₹1,000 using an assumed cost of ₹250/m (`GET /api/simulate` → `repair_ranking`).
- **Simulated English Alert Preview:** Official-approval workflow for drafting English-only modeled alerts (**simulated** — no real SMS, voice call, or WhatsApp messages are sent).
- **Possible Stagnant Water Flag:** Identifies slow-draining roads in the 2-hour recovery tail as a model estimate (`GET /api/forecast` → `stagnant_roads`).
- **Reports:** PDF report (`floodwhy360-report.pdf`) with non-blank 3D/Satellite map snapshot + copyable WhatsApp summary from all three modes.
- **Isolated SWMM Execution:** Every PySWMM run uses its own temporary directory (`tempfile.TemporaryDirectory`) so concurrent requests/processes cannot overwrite each other's files.

## AI Surrogate (Random Forest)
- Trained on 2,000 SWMM runs (`1,600` train / `400` held-out test) saved at `backend/data/surrogate.joblib` (`14.38 MB`, `scikit-learn==1.10.0`).
- Held-out test metrics (`backend/data/surrogate_metrics.json`): **Total R² = 0.9993**, **Total MAE = 1,431.0 m³**, **Junction R² = 0.9979**, **Junction MAE = 40.4 m³**.
- Used **only** in What-If Simulation for instant slider estimates (not calibrated as per-road % confidence). Live Monitoring and Forecast always use PySWMM directly.

> **Data & Assumptions Notice:**
> - **Roads & Vulnerable Places (real):** OpenStreetMap via OSMnx (`backend/data/area.geojson`: 48 junctions, 66 road segments; `backend/data/vulnerable_places.geojson`: 17 POIs, ODbL).
> - **Terrain elevation (real, buildings/trees removed):** **FABDEM** (`projects/sat-io/open-datasets/FABDEM`, `6.23 m`–`12.00 m MSL`, CC BY-NC-SA 4.0, Hawker et al. 2022, DOI: `10.1088/1748-9326/ac4d4f`).
> - **Weather (model estimate):** Open-Meteo (`https://api.open-meteo.com/v1/forecast`, `Asia/Kolkata`), not direct weather station observations.
> - **Tide datum (real reference):** Survey of India / PSMSL Apollo Bandar (`MSL = CD - 2.50 m`). Tide heights are **assumed (`2.0 m CD`)** unless a verified tide API or `backend/data/tide_timetable.csv`/`.json` is configured.
> - **Stormwater drains (assumed):** Pipe diameters (`0.45–2.40 m`, outfall `2.45 m`, Rational + Manning at BRIMSTOWAD `50 mm/h`), depth (`3.0 m`), blockages (`backend/data/drain_conditions.json`), and desilting costs (`₹250/m`) are **assumed**.
> - **Risk levels, not depth in cm:** Roads use relative modeled risk levels (`Low`, `Moderate`, `High`, `Severe`). SWMM uses `ALLOW_PONDING NO`; overflow volume does not equal street water depth.
> - **Limitations:** BMC holding tanks and dewatering pumps are not modeled; output is not validated against real flood observations.

## Run Locally on Windows (PowerShell)

**Terminal 1 — Backend:**
```powershell
cd D:\Projects\WebThon\backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --port 8000
```

**Terminal 2 — Frontend:**
```powershell
cd D:\Projects\WebThon\frontend
npm install
npm run dev
```
Open `http://localhost:5173`.

## Tests & Build
```powershell
cd D:\Projects\WebThon\backend; .\.venv\Scripts\pytest.exe -v
cd D:\Projects\WebThon\frontend; node --test src/report.test.mjs; npm run build
```

## Deployment (Render)
Deployed as a single Docker web service via [render.yaml](render.yaml) and [Dockerfile](Dockerfile):
- Stage 1 (`node:20-slim`) builds `frontend/dist` and copies MapLibre's worker (`maplibre-gl-worker.mjs`) into `dist/assets/`.
- Stage 2 (`python:3.13-slim`) installs `backend/requirements.txt` (including `tzdata`) and serves both the FastAPI `/api/*` endpoints and the built frontend on `${PORT:-8000}` with health check `/healthz`.
- Optional env var: `ALLOWED_ORIGINS` (defaults to `http://localhost:5173`).

## Project Structure
```text
WebThon/
├── Dockerfile                    # Multi-stage Docker build (Node + Python 3.13)
├── .dockerignore                 # Excludes local caches, venv, and secrets
├── render.yaml                   # Render single-service Blueprint config
├── README.md                     # Project overview, data sources, and run guide
├── backend/
│   ├── main.py                   # FastAPI server, API routes, and SPA static serving
│   ├── config.py                 # Model parameters, datum offset, thresholds, assumptions
│   ├── model.py                  # PySWMM DYNWAVE engine, drain ranking, AI surrogate loader
│   ├── forecast.py               # 3h Open-Meteo forecast + 2h recovery + stagnant flag
│   ├── live.py                   # Live Monitoring orchestrator (6h rain warm-up + SWMM)
│   ├── weather.py                # Open-Meteo weather client, unit conversion, TTL cache
│   ├── tide.py                   # Tide provider abstraction (API / timetable / assumed)
│   ├── drains.py                 # Drain condition loader (drain_conditions.json)
│   ├── fetch_data.py             # Offline script to fetch OSM road network & terrain
│   ├── fetch_places.py           # Offline script to fetch OSM hospitals/schools/elder homes
│   ├── train_surrogate.py        # Offline script to train the Random Forest surrogate
│   ├── requirements.txt          # Python dependencies (pinned scikit-learn==1.10.0)
│   ├── test_model.py             # Hydraulic model, continuity, and cleaning plan tests
│   ├── test_forecast.py          # Forecast parsing, timestamps, and recovery tests
│   ├── test_weather_and_live.py  # Weather conversion, cache, tide, drain, and live tests
│   ├── test_floodwhy.py          # Places, repair ranking, concurrency, and stagnant tests
│   └── data/
│       ├── area.geojson               # Hindmata roads (66) & junctions (48) + FABDEM
│       ├── vulnerable_places.geojson  # 17 OSM POIs (9 hospitals, 8 schools, 0 elder homes)
│       ├── drain_conditions.json      # Configured per-drain blockage assumptions
│       ├── sample_forecast.json       # Explicit-only synthetic monsoon demo forecast
│       ├── surrogate.joblib           # Pre-trained Random Forest model (14.38 MB)
│       └── surrogate_metrics.json     # Held-out test metrics (R² & MAE)
└── frontend/
    ├── index.html                # App shell (title: FloodWhy 360)
    ├── package.json              # Frontend dependencies and scripts
    ├── package-lock.json         # Locked npm dependencies
    ├── vite.config.js            # Vite config + MapLibre v6 worker copy plugin
    └── src/
        ├── main.jsx              # React app, MapLibre 3D/Satellite map, panels & modals
        ├── components.jsx        # Compact rainfall/overflow bar charts & weather icon
        ├── report.js             # PDF report & WhatsApp summary generator
        ├── report.test.mjs       # Report total and source-attribution tests
        └── style.css             # Dark glass dashboard styling
```
