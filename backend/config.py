"""Every value here is ASSUMED for the demo. Replace with surveyed data."""
ORIGIN = (19.070, 72.875)          # lat, lon of the top-left junction
STEP_LAT, STEP_LON = 0.0018, 0.0022
ROWS, COLS = 3, 4
TOP_GROUND_M = 6.0                 # ground level at junction J00
ROW_FALL_M, COL_FALL_M = 0.6, 0.4  # land slopes down towards the outfall
DRAIN_DEPTH_M = 1.5
PIPE_DIAMETER_M, MAIN_DIAMETER_M = 0.5, 1.2
PIPE_LENGTH_M = 220
CATCHMENT_HA = 8.0                 # area draining into each junction
IMPERVIOUS_PCT = 85
STORM_HOURS = 2
SILTED = ["C01", "C11", "M1", "R02"]   # drains assumed to be blocked
