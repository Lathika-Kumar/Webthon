# FloodTwin AI: Antigravity tasks

Run one task at a time, in order. After each push, send Claude "Task N pushed" for review.

## Rules (paste once, at the start of every new chat)
```
Project: FloodTwin AI, an urban flood digital twin (FastAPI + PySWMM backend, React + Leaflet frontend).
Read README.md and the code before changing anything.
Do only the task I give you. Label every assumed value. Never invent data or results.
Never commit keys, credentials or .env files.
After the task: run `pytest` in backend and `npm run build` in frontend. If both pass, commit with
a message starting "Task N:" and push to origin main. Never force push.
Then tell me what changed, what you assumed and what did not work.
```

## Task 0: Run the starter and push it
```
Task 0. This folder holds a starter project. Set up the backend virtual environment and the frontend,
run both, and confirm the sliders change the map at http://localhost:5173.
If git is not set up, run git init, use branch main, and add remote
https://github.com/Lathika-Kumar/Webthon.git. Check that .gitignore excludes node_modules and .venv.
Commit and push.
```
Done when: the code is visible on GitHub.

## Task 1: Use a real area
```
Task 1. Replace the made-up grid with a real 1 sq km area. Ask me for its centre coordinates first.
Get roads with OSMnx and ground elevation from Google Earth Engine (COPERNICUS/DEM/GLO30).
Write a one-time script that saves both to backend/data/area.geojson so the app runs offline.
Build the drain network along the roads, flowing downhill to an outfall. Drain sizes are assumed:
keep them in config.py. Add an OpenStreetMap basemap with attribution.
```
Before this: register an Earth Engine Cloud project and sign in yourself.
Done when: roads on the map match the basemap and tests pass.

## Task 2: Causes and alerts
```
Task 2. Review how model.py decides the cause. It removes one factor at a time, and "Heavy rainfall"
is tested by lowering rain to 25 mm/h, which may make rain win too often. Show the share of each
factor for a road instead of a single label. Show street names in alerts, with a recommended action
for each severity. Add tests for the causes.
```
Done when: clicking a road shows severity, factor shares and an action.

## Task 3: Scenarios and preventive actions
```
Task 3. Add preset scenarios: normal monsoon, extreme rain, rain at high tide, drain failure.
Add actions the user can try: clean a chosen drain, widen a pipe, add a pump at the outfall.
Show flooding before and after side by side.
```
Done when: one click shows how much an action reduces flooding.

## Task 4: ML surrogate
```
Task 4. Write a script that runs SWMM for about 2000 random combinations of rain, tide and blockage,
and train a Random Forest to predict flood volume at each junction. Keep 20% as a test set and report
the real error. Add it as a "fast prediction" option, with SWMM still the reference.
```
Done when: you can state the test error and both speeds.

## Task 5: Dashboard polish
```
Task 5. Improve the UI: severity legend, clear loading and error states, highlight a road when its
alert is clicked, and a layout that works on a laptop projector and a phone. Do not change the model.
```

## Task 6: Demo readiness
```
Task 6. Test a fresh clone using only README.md and fix any gaps. Add a section listing all
assumptions and limitations, and a 3-minute demo script.
```
If time is short, finish Tasks 0 to 3 and 6.
