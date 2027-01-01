# Forecast Implementation

## Timestamp Selection Fix
The original `backend/forecast.py` selected `list(m15["precipitation"])[:12]` and discarded date strings, which could include past intervals and break across midnight/month/year transitions.

The updated pipeline in `backend/weather.py` and `backend/forecast.py`:
- Parses complete ISO-8601 date+time values as timezone-aware `Asia/Kolkata` (`IST`) timestamps.
- Deduplicates repeated timestamps and rejects mismatched array lengths.
- Sorts chronologically and checks interval continuity (flags any gaps).
- Separates completed history (up to 24 × 15-min intervals = 6 hours) from strictly future forecast intervals (12 × 15-min intervals = 3 hours).
- Never silently pads missing intervals with `0.0`.
- Falls back to volume-conserving hourly disaggregation (`temporal_resolution="hourly_derived"`) if `minutely_15` forecast data is incomplete.

## Continuous Hydraulic Warm-Up & Recovery
`forecast.simulate_forecast()` runs a single continuous PySWMM `DYNWAVE` simulation covering:
1. **Historical warm-up** (`history_frames`, separated from forecast totals).
2. **Forecast rainfall** (12 × 15-min intervals = 3 hours).
3. **Assumed drainage recovery** (8 × 15-min intervals = 2 hours), explicitly labeled:
   *"Simulated drainage recovery assuming rainfall stops."*

## Synthetic Demo Separation
`backend/data/sample_forecast.json` is never loaded automatically on API failure. It is accessible only via explicit request (`GET /api/forecast?sample=true` or the **Run Demo Monsoon Scenario** button) and is clearly labeled *"Demonstration using synthetic rainfall data."*
