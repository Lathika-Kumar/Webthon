"""Every hydraulic, terrain-fallback, and datum value here is ASSUMED for the demo unless replaced by surveyed BMC / Earth Engine data."""

# Area definition (geocoded via Nominatim/OSMnx)
AREA_NAME = "Hindmata, Dadar East, Mumbai"
AREA_QUERY = "Hindmata, Mumbai, India"
AREA_RADIUS_M = 500  # ~1 sq km (1000 m x 1000 m) around the geocoded centre

# Elevation & Tide Datum
# Source: Survey of India / PSMSL Apollo Bandar (Mumbai) tide gauge:
# Mean Sea Level (MSL) is +2.50 m above Chart Datum (CD).
# Therefore: tide_msl = tide_cd + CD_TO_MSL_OFFSET_M
ELEVATION_DATUM = "MSL (EGM2008)"
TIDE_DATUM = "Mumbai Chart Datum (CD)"
CD_TO_MSL_OFFSET_M = -2.50
SEA_OUTFALL_INVERT_M = 0.0    # ASSUMED coastal outfall invert at 0.0 m MSL (+2.50 m CD)

# ASSUMED terrain slope parameters (used ONLY when Google Earth Engine is not signed in)
ASSUMED_BASE_GROUND_M = 3.5     # m MSL at Hindmata outfall
ASSUMED_SLOPE_M_PER_M = 0.0025  # 0.25% urban road grade rising upstream from outfall

# Published Mumbai stormwater drain design standard (BRIMSTOWAD, MCGM/BMC)
# Legacy British-era drains: 25 mm/h; BRIMSTOWAD upgraded design intensity: 50 mm/h.
# Source: MCGM/BMC BRIMSTOWAD Report (Brihanmumbai Storm Water Disposal System).
DESIGN_RAINFALL_MM_H = 50.0
RUNOFF_COEFF = 0.90             # ASSUMED Rational Method C matching 90% imperviousness
MANNING_N = 0.013               # Concrete storm drain Manning roughness
MIN_PIPE_DIAMETER_M = 0.45      # Minimum assumed urban storm drain diameter (m)
PIPE_SIZE_STEP_M = 0.05         # Round Manning diameters up to nearest 0.05 m

# ASSUMED stormwater drain network parameters along real roads
DRAIN_DEPTH_M = 3.0             # Depth below ground so sized trunk/outfall pipes (up to 2.45 m) fit below grade
OUTFALL_LENGTH_M = 120.0
CATCHMENT_HA = 2.1              # ASSUMED contributing area per junction (~100 ha / 48 junctions)
IMPERVIOUS_PCT = 90             # ASSUMED dense urban imperviousness in Dadar East (%)
STORM_HOURS = 2
DRAIN_HOURS = 2                 # Extra drain-out period after storm ends (Manual & Forecast)

# Relative modeled risk level thresholds (internal volume-per-length classification; thresholds unchanged)
SEV_MODERATE_M3_PER_M = 0.5
SEV_HIGH_M3_PER_M = 1.5
SEV_SEVERE_M3_PER_M = 3.0

# Phase 3: Live weather, caching, history, tide, and default drain configuration
TIMEZONE = "Asia/Kolkata"
WEATHER_REFRESH_MINUTES = 15
WEATHER_CACHE_TTL_SECONDS = 900
WEATHER_TIMEOUT_SECONDS = 10
WEATHER_MAX_RETRIES = 2
RAINFALL_HISTORY_HOURS = 6
FORECAST_HOURS = 3
DEFAULT_BLOCKAGE_PCT = 20       # ASSUMED baseline blockage when no inspection record exists
ASSUMED_TIDE_CD_M = 2.0         # ASSUMED tide fallback when no verified timetable/API is available

# ASSUMED desilting cost for benefit-per-rupee repair ranking (INR per meter of drain length)
ASSUMED_DESILTING_COST_INR_PER_M = 250.0

# Weather & operational monitoring settings (configurable via env vars in weather.py)
TIMEZONE_NAME = "Asia/Kolkata"
WEATHER_API_BASE_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_REFRESH_MINUTES = 15
WEATHER_CACHE_TTL_SECONDS = 900
WEATHER_TIMEOUT_SECONDS = 10
WEATHER_MAX_RETRIES = 2
RAINFALL_HISTORY_HOURS = 6
MIN_RAINFALL_HISTORY_HOURS = 3
FORECAST_HOURS = 3
FORECAST_STEP_MINUTES = 15

# Tide provider defaults (ASSUMED fallback when no verified tide API/timetable is available)
TIDE_STATION_NAME = "Mumbai Harbour / Apollo Bandar"
DEFAULT_ASSUMED_TIDE_CD_M = 2.0
TIDE_TIMETABLE_FILE = "tide_timetable.json"

# Local drain condition defaults (ASSUMED baseline until verified BMC inspection data is loaded)
DEFAULT_BLOCKAGE_PCT = 20
DRAIN_CONDITIONS_FILE = "drain_conditions.json"
