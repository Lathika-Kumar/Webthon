# FloodTwin AI (Webathon 3.0, PS22)

Interactive 3D urban flood digital twin for **Hindmata, Dadar East, Mumbai** (`19.009285, 72.841870`), built with **FastAPI + PySWMM** on the backend and **React + MapLibre GL** on the frontend.

## Three Operating Modes
1. **Live Monitoring** *(default)* — Automatically retrieves current Open-Meteo model-estimated weather, 6-hour rainfall history, tide reference, and configured drain conditions, then runs continuous PySWMM `DYNWAVE` with zero manual sliders. Auto-refreshes every 15 minutes.
2. **Forecast** — Uses strictly future 3-hour (12 × 15-min) Open-Meteo rainfall + 2-hour assumed zero-rain drainage recovery tail, with full playback (`Play/Pause/Restart/Prev/Next/Jump to peak/1x–4x`). Synthetic `sample_forecast.json` is accessible **only** via the explicit **"Run Demo Monsoon Scenario"** button.
3. **What-If Simulation** — Preserves manual sliders (`rain`, `tide`, `blockage`), scenario presets, AI Estimate (Random Forest), `"SWMM Simulated"`, drain cleaning + Undo, 3-drain cleaning plan, scenario comparison, and **"Init from live"** / **"Reset scenario"**.

**Reports** (PDF with non-blank 3D map snapshot + WhatsApp summary copy) are accessible from all three modes.

> **Data & Assumptions Notice:**
> - **Roads (real):** OpenStreetMap via OSMnx (`backend/data/area.geojson`, 48 junctions, 66 road segments).
> - **Terrain elevation (real, buildings/trees removed):** **FABDEM** (`projects/sat-io/open-datasets/FABDEM`, `6.23 m`–`12.00 m MSL`, CC BY-NC-SA 4.0, Hawker et al. 2022, DOI: `10.1088/1748-9326/ac4d4f`).
> - **Weather (model estimate):** Open-Meteo (`https://api.open-meteo.com/v1/forecast`, `Asia/Kolkata`), not direct weather station observations.
> - **Tide datum (real reference):** Survey of India / PSMSL Apollo Bandar (`MSL = CD - 2.50 m`). Tide heights are **assumed (`2.0 m CD`)** unless a verified tide API or `backend/data/tide_timetable.csv`/`.json` is configured.
> - **Stormwater drains (assumed):** Pipe diameters (`0.45–2.40 m`, outfall `2.45 m`, Rational + Manning at BRIMSTOWAD `50 mm/h`), depth (`3.0 m`), and blockages (`backend/data/drain_conditions.json`) are **assumed**.
> - **Limitations:** BMC holding tanks and dewatering pumps are not modeled; SWMM uses `ALLOW_PONDING NO`; output is not validated against real flood observations.

## Run on Windows (PowerShell)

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

## Documentation
- [docs/LIVE_WEATHER_INTEGRATION.md](docs/LIVE_WEATHER_INTEGRATION.md)
- [docs/FORECAST_IMPLEMENTATION.md](docs/FORECAST_IMPLEMENTATION.md)
- [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md)
- [docs/PHASE_3_TEST_REPORT.md](docs/PHASE_3_TEST_REPORT.md)

## Operating Modes (Phase 3)
FloodTwin AI opens directly in **Live Monitoring** and automatically retrieves current weather, 6-hour rainfall history, 3-hour forecast, tide conditions, and configured drain blockage values:
1. **Live Monitoring** (default) — Read-only weather card, 6h rainfall history chart, live SWMM hydraulic simulation, affected roads, alerts, and bottom status bar. Auto-refreshes every 15 minutes.
2. **Forecast** — Automatic 3-hour Open-Meteo rainfall forecast + 2-hour assumed zero-rain recovery with continuous historical warm-up, playback controls (`Play/Pause/Restart/Prev/Next/Peak/1x-4x`), interactive charts, and explicit **Run Demo Monsoon Scenario** button (never auto-selected on error).
3. **What-If Simulation** — Preserves manual sliders, presets, AI instant estimate, SWMM simulation, drain cleaning plan, scenario comparison, and **Use latest weather** / **Reset scenario** buttons.

See `docs/LIVE_WEATHER_INTEGRATION.md`, `docs/FORECAST_IMPLEMENTATION.md`, `docs/DATA_SOURCES.md`, and `docs/PHASE_3_TEST_REPORT.md`.

### Phase 3 Verification Commands (Windows PowerShell)
```powershell
cd backend; .\.venv\Scripts\pytest.exe test_forecast.py test_weather_and_live.py -v
cd frontend; node --test src/report.test.mjs; node node_modules/vite/bin/vite.js build
```
