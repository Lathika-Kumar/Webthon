"""Every hydraulic, terrain-fallback, and datum value here is ASSUMED for the demo unless replaced by surveyed BMC / Earth Engine data."""

# Area definition (geocoded via Nominatim/OSMnx)
AREA_NAME = "Hindmata, Dadar East, Mumbai"
AREA_QUERY = "Hindmata, Mumbai, India"
AREA_RADIUS_M = 500  # ~1 sq km (1000 m x 1000 m) around the geocoded centre

# Elevation & Tide Datum (ASSUMED / standard Mumbai port datum relationship)
# Copernicus DEM GLO-30 (and our assumed terrain) is referenced to Mean Sea Level (MSL / EGM2008).
# Mumbai tide tables (Apollo Bandar) are referenced to Chart Datum (CD), which is ~2.51 m below MSL.
# Therefore: tide_msl = tide_cd + CD_TO_MSL_OFFSET_M
ELEVATION_DATUM = "MSL (EGM2008)"
TIDE_DATUM = "Mumbai Chart Datum (CD)"
CD_TO_MSL_OFFSET_M = -2.51

# ASSUMED terrain slope parameters (used ONLY when Google Earth Engine is not signed in)
ASSUMED_BASE_GROUND_M = 3.5   # m MSL at Hindmata low-lying basin
ASSUMED_MIN_GROUND_M = 3.2    # m MSL floor

# ASSUMED stormwater drain network parameters along real roads
DRAIN_DEPTH_M = 1.5
PIPE_DIAMETER_M = 0.45        # ASSUMED side-street storm drain diameter (m)
MAIN_DIAMETER_M = 0.9         # ASSUMED arterial/main storm drain diameter (m)
OUTFALL_LENGTH_M = 120.0
CATCHMENT_HA = 2.1            # ASSUMED contributing area per junction (~100 ha / 48 junctions)
IMPERVIOUS_PCT = 90           # ASSUMED dense urban imperviousness in Dadar East (%)
STORM_HOURS = 2
SILTED_COUNT = 4              # number of assumed silted/blocked drains (selected from main/central roads)
