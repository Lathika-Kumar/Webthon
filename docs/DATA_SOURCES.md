# Data Sources & Assumptions

| Component | Source | Status | Notes |
|---|---|---|---|
| Road network | OpenStreetMap via OSMnx (`backend/data/area.geojson`) | Real | 48 junctions, 66 road segments (ODbL) |
| Terrain elevation | FABDEM (`projects/sat-io/open-datasets/FABDEM`) | Real | 6.23–12.00 m MSL, CC BY-NC-SA 4.0, Hawker et al. (2022) |
| Weather & rainfall | Open-Meteo Forecast API | Model Estimate | `Asia/Kolkata`, not direct rain-gauge observations |
| Tide datum | Survey of India / PSMSL Apollo Bandar | Reference | `MSL = CD - 2.50 m` |
| Tide levels | `backend/tide.py` (API/timetable/fallback) | **ASSUMED** | Fallback `2.0 m CD` (`-0.50 m MSL`) when no verified feed/timetable is configured |
| Drain network & diameters | Rational + Manning (BRIMSTOWAD 50 mm/h) | **ASSUMED** | Not surveyed BMC GIS data |
| Drain blockage | `backend/data/drain_conditions.json` | **ASSUMED** | 66 drains initialized to 20% baseline (`source: "assumed"`, `verification_status: "unverified"`) |
| Pumps & holding tanks | Hindmata BMC infrastructure | Not Modeled | Excluded from this phase |
| Hydraulic engine | PySWMM / EPA SWMM `DYNWAVE` | **SIMULATED** | `ALLOW_PONDING NO`; overflow volume ≠ surface flood depth |
| ML Surrogate | Scikit-learn Random Forest (`surrogate.joblib`) | What-If Only | Used for instant slider previews in What-If Simulation only |
