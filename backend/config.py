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
ASSUMED_BASE_GROUND_M = 3.5   # m MSL at Hindmata outfall
ASSUMED_SLOPE_M_PER_M = 0.0025  # 0.25% urban road grade rising upstream from outfall

# ASSUMED stormwater drain network parameters along real roads
DRAIN_DEPTH_M = 1.5
PIPE_DIAMETER_M = 0.45        # ASSUMED side-street storm drain diameter (m)
MAIN_DIAMETER_M = 0.9         # ASSUMED arterial/main storm drain diameter (m)
OUTFALL_LENGTH_M = 120.0
CATCHMENT_HA = 2.1            # ASSUMED contributing area per junction (~100 ha / 48 junctions)
IMPERVIOUS_PCT = 90           # ASSUMED dense urban imperviousness in Dadar East (%)
STORM_HOURS = 2
