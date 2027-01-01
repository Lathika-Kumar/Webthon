# Phase 3 Test Report

## Baseline (Before Changes, Commit `fa5230b`)
- `git status`: Clean working tree at `fa5230b` ("Task 11.1: imagery credit"). No commits after `fa5230b`.
- Frontend report tests (`node --test src/report.test.mjs`): **1/1 PASS**.
- Frontend production build (`node node_modules/vite/bin/vite.js build`): **PASS** (5.69s, 434 modules).
- Note: Running `npx vite build` directly hit a Node v24 wrapper issue (`Could not determine Node.js install directory`); invoking `node node_modules/vite/bin/vite.js build` works cleanly.

## Phase 3 Verification Results

| Check | Status | Details |
|---|---|---|
| `test_forecast.py` (5 tests) | **PASS** | No invented fallback, strict IST timestamps, hourly fallback, peak & recovery |
| `test_weather_and_live.py` (11 tests) | **PASS** | Unit conversion, volume conservation, midnight/month transitions, dedup, cache hit/stale/unavailable, concurrency dedup, tide fallback, drain loader, dry & wet live simulation |
| `test_model.py` key checks | **PASS** | `all_drains_flow_downhill`, `manual_matches_forecast_for_constant_rain`, `drains_sized_by_rational_manning_and_severity_comparable` passed |
| Live Open-Meteo API check | **PASS** | Real HTTP call succeeded in 909 ms; returned `19.015816, 72.86982`, 24/24 history intervals, 12/12 future intervals crossing midnight (`2026-12-29T22:30` → `2026-12-30T01:30`) |
| Live PySWMM simulation (`live.py`) | **PASS** | 52 ms continuous 6h history warm-up (`0 m³` overflow in dry weather) |
| Live Forecast simulation (`forecast.py`) | **PASS** | 84 ms continuous history + 3h forecast + 2h recovery (20 frames, `0.0%` runoff/routing continuity error) |
| Frontend report tests (`node --test src/report.test.mjs`) | **PASS** | 2/2 tests pass (What-If + Live Monitoring source/freshness checks) |
| Frontend production build (`node node_modules/vite/bin/vite.js build`) | **PASS** | Built cleanly in 5.03s (435 modules) |
| Live Tide API | **ASSUMED** | No unauthenticated verified Mumbai tide API configured; modular `tide.py` supports verified timetable import (CSV/JSON) and falls back explicitly to `2.0 m CD` |
| Drain blockage sensors/records | **ASSUMED** | All 66 drains in `backend/data/drain_conditions.json` set to documented 20% baseline (`source: "assumed"`) |
| Headless browser E2E check | **BLOCKED** | Not executed in this session (API/build/unit checks passed) |
