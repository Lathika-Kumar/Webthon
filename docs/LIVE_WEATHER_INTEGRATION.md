# Live Weather Integration

## Overview
FloodTwin AI uses **Open-Meteo** (`https://api.open-meteo.com/v1/forecast`) as its primary weather provider through the shared backend module [`backend/weather.py`](../backend/weather.py).

Coordinates are loaded from `backend/data/area.geojson` (`19.009285, 72.841870`, timezone `Asia/Kolkata`). Open-Meteo snaps these coordinates to its nearest model grid cell (verified live: `19.015816, 72.86982`).

## Variables Requested
- **`current`**: `temperature_2m`, `relative_humidity_2m`, `precipitation`, `rain`, `weather_code`, `wind_speed_10m`, `cloud_cover`, `surface_pressure`
- **`minutely_15`**: `precipitation`, `rain` (with `past_minutely_15=32`, `forecast_minutely_15=24`)
- **`hourly`**: `precipitation`, `rain`, `precipitation_probability`, `temperature_2m`, `relative_humidity_2m`, `weather_code` (with `past_hours=8`, `forecast_hours=7`)

## Rainfall Unit Conversion
- 15-minute accumulation: `intensity_mm_h = precipitation_mm × 60 / 15`
- Hourly accumulation: `intensity_mm_h = precipitation_mm × 60 / 60`
- Current interval in seconds: `intensity_mm_h = precipitation_mm × 3600 / interval_seconds`
- Hourly disaggregation to 15-minute steps divides accumulation by 4 (`hourly_mm / 4` per step), conserving total rainfall volume so intensity remains `hourly_mm` mm/h.
- Unrounded float precision is preserved internally. Missing (`null`) values are never silently converted to `0`.

## Caching, Refresh & Fallback Policy
Configurable in `backend/config.py` / environment variables:
- `WEATHER_REFRESH_MINUTES = 15`
- `WEATHER_CACHE_TTL_SECONDS = 900`
- `WEATHER_TIMEOUT_SECONDS = 10`
- `WEATHER_MAX_RETRIES = 2`

Thread-safe single-flight locking deduplicates concurrent requests. Fallback priority is strictly:
1. Fresh Open-Meteo response.
2. Latest valid cached snapshot marked `is_stale=True` (`cache_status="stale_fallback"`).
3. Explicit `status="unavailable"` (never invented sample rainfall).

## Data Labeling
Open-Meteo outputs are model estimates (and for India, `minutely_15` may be interpolated from hourly model outputs). They are never described as direct rain-gauge observations.
