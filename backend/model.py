"""Builds a SWMM input file for a scenario, runs it and explains the result."""
import tempfile, threading
from functools import lru_cache
from pathlib import Path
from pyswmm import Simulation, Nodes
import config as c

LOCK = threading.Lock()  # SWMM allows one simulation at a time per process
node = lambda r, col: f"J{r}{col}"

def network():
    nodes = {node(r, k): {"ground": c.TOP_GROUND_M - r * c.ROW_FALL_M - k * c.COL_FALL_M,
                          "pos": [c.ORIGIN[0] - r * c.STEP_LAT, c.ORIGIN[1] + k * c.STEP_LON]}
             for r in range(c.ROWS) for k in range(c.COLS)}
    pipes = {}
    for k in range(c.COLS):                      # north-south side drains
        for r in range(c.ROWS - 1):
            pipes[f"C{r}{k}"] = (node(r, k), node(r + 1, k), c.PIPE_DIAMETER_M)
    for r in range(c.ROWS - 1):                  # cross drains
        for k in range(c.COLS - 1):
            pipes[f"R{r}{k}"] = (node(r, k), node(r, k + 1), c.PIPE_DIAMETER_M)
    for k in range(c.COLS - 1):                  # main drain along the low side
        pipes[f"M{k}"] = (node(c.ROWS - 1, k), node(c.ROWS - 1, k + 1), c.MAIN_DIAMETER_M)
    pipes["OUT"] = (node(c.ROWS - 1, c.COLS - 1), "SEA", c.MAIN_DIAMETER_M)
    return nodes, pipes

def inp_text(rain, tide, blocks):
    nodes, pipes = network()
    low = min(n["ground"] for n in nodes.values()) - c.DRAIN_DEPTH_M
    end = c.STORM_HOURS + 1
    L = ["[OPTIONS]", "FLOW_UNITS CMS", "INFILTRATION HORTON", "FLOW_ROUTING DYNWAVE",
         "START_DATE 01/01/2026", "START_TIME 00:00:00", "END_DATE 01/01/2026",
         f"END_TIME {end:02d}:00:00", "REPORT_STEP 00:05:00", "WET_STEP 00:01:00",
         "DRY_STEP 00:05:00", "ROUTING_STEP 5", "ALLOW_PONDING NO",
         "[RAINGAGES]", "G INTENSITY 0:05 1.0 TIMESERIES T",
         "[TIMESERIES]", f"T 0:00 {rain}", f"T {c.STORM_HOURS}:00 0",
         "[SUBCATCHMENTS]"]
    L += [f"S{n} G {n} {c.CATCHMENT_HA} {c.IMPERVIOUS_PCT} 120 1 0" for n in nodes]
    L += ["[SUBAREAS]"] + [f"S{n} 0.015 0.1 1 3 25 OUTLET" for n in nodes]
    L += ["[INFILTRATION]"] + [f"S{n} 50 5 4 7 0" for n in nodes]
    L += ["[JUNCTIONS]"] + [f"{n} {v['ground'] - c.DRAIN_DEPTH_M:.2f} {c.DRAIN_DEPTH_M} 0 0 0"
                            for n, v in nodes.items()]
    L += ["[OUTFALLS]", f"SEA {low - 0.3:.2f} FIXED {tide} NO", "[CONDUITS]"]
    L += [f"{p} {a} {b} {c.PIPE_LENGTH_M} 0.013 0 0" for p, (a, b, _) in pipes.items()]
    L += ["[XSECTIONS]"]
    for p, (_, _, d) in pipes.items():
        # A blocked pipe keeps only part of its diameter.
        d_eff = d * (1 - 0.8 * blocks.get(p, 0) / 100)
        L.append(f"{p} CIRCULAR {d_eff:.3f} 0 0 0 1")
    return "\n".join(L) + "\n"

@lru_cache(maxsize=512)
def _run(rain, tide, blocks):
    with LOCK, tempfile.TemporaryDirectory() as d:
        f = Path(d) / "m.inp"
        f.write_text(inp_text(rain, tide, dict(blocks)))
        with Simulation(str(f)) as sim:
            for _ in sim:
                pass
            # flooding_volume: water that spilled onto the street, in m3
            return {n.nodeid: n.statistics["flooding_volume"] for n in Nodes(sim) if n.nodeid != "SEA"}

def run(rain, tide, blocks):
    return dict(_run(rain, tide, tuple(sorted(blocks.items()))))

def severity(m3):
    return "Severe" if m3 > 500 else "High" if m3 > 150 else "Moderate" if m3 > 20 else "Low"

def simulate(rain, tide, blockage):
    nodes, pipes = network()
    blocks = {p: blockage for p in c.SILTED}
    flood = run(rain, tide, blocks)
    total = sum(flood.values())
    # Causes: remove one factor at a time and see how much flooding disappears.
    without = {"Blocked drains": run(rain, tide, {}),
               "High tide": run(rain, 0.0, blocks),
               "Heavy rainfall": run(min(rain, 25), tide, blocks)}
    roads = []
    for p, (a, b, _) in pipes.items():
        if b == "SEA":
            continue
        worst = max((a, b), key=lambda n: flood[n])
        v = flood[worst]
        drop = {k: v - w[worst] for k, w in without.items()}
        cause = max(drop, key=drop.get)
        if drop[cause] <= 1:
            cause = "Drain capacity"
        roads.append({"id": p, "path": [nodes[a]["pos"], nodes[b]["pos"]], "volume": round(v),
                      "severity": severity(v), "cause": cause if v > 20 else None})
    priority = []
    for p in c.SILTED:
        if blockage:
            saved = total - sum(run(rain, tide, {k: v for k, v in blocks.items() if k != p}).values())
            priority.append({"drain": p, "saved": round(saved)})
    priority.sort(key=lambda x: -x["saved"])
    return {"total": round(total), "roads": roads, "priority": priority}
