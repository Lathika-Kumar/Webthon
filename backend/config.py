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

# Comparable road flood severity thresholds in m3 per meter of road length (m3/m)
# Equivalent to average ponding depth on an assumed 10 m wide urban road:
#   < 0.5 m3/m  (< 5 cm)   -> Low
#   0.5-1.5     (5-15 cm)  -> Moderate
#   1.5-3.0     (15-30 cm) -> High
#   >= 3.0      (>= 30 cm) -> Severe
ASSUMED_ROAD_WIDTH_M = 10.0
SEV_MODERATE_M3_PER_M = 0.5
SEV_HIGH_M3_PER_M = 1.5
SEV_SEVERE_M3_PER_M = 3.0
