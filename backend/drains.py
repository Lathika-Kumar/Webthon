"""Local drain condition loader for FloodTwin AI."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import config as c
import model

CONDITIONS_FILE = Path(__file__).parent / "data" / c.DRAIN_CONDITIONS_FILE
VALID_SOURCES = {"assumed", "manual_inspection", "municipal_record", "sensor"}
TRANSPARENCY_MSG = (
    "Drain conditions are based on configured assumptions unless verified inspection data is available."
)


def load_drain_conditions() -> dict[str, Any]:
    _, _, pipes, _ = model.load_area()
    by_id: dict[str, dict[str, Any]] = {}

    file_loaded = False
    if CONDITIONS_FILE.exists():
        raw = json.loads(CONDITIONS_FILE.read_text(encoding="utf-8"))
        entries = raw.get("drains", raw) if isinstance(raw, dict) else raw
        if isinstance(entries, list):
            file_loaded = True
            for row in entries:
                did = str(row.get("drain_id", ""))
                if did not in pipes:
                    continue
                src = str(row.get("source", "assumed"))
                if src not in VALID_SOURCES:
                    src = "assumed"
                pct = max(0, min(100, int(round(float(row.get("blockage_percent", c.DEFAULT_BLOCKAGE_PCT))))))
                by_id[did] = {
                    "drain_id": did,
                    "name": pipes[did]["name"],
                    "blockage_percent": pct,
                    "source": src,
                    "last_updated": row.get("last_updated"),
                    "verification_status": str(row.get("verification_status", "unverified")),
                }

    drains_list: list[dict[str, Any]] = []
    blocks_map: dict[str, int] = {}
    known_count = 0
    assumed_count = 0
    inspection_timestamps: list[str] = []

    for pid in sorted(pipes.keys()):
        item = by_id.get(pid)
        if item is None:
            item = {
                "drain_id": pid,
                "name": pipes[pid]["name"],
                "blockage_percent": int(c.DEFAULT_BLOCKAGE_PCT),
                "source": "assumed",
                "last_updated": None,
                "verification_status": "unverified",
            }
        drains_list.append(item)
        blocks_map[pid] = item["blockage_percent"]
        if item["source"] == "assumed":
            assumed_count += 1
        else:
            known_count += 1
            if item.get("last_updated"):
                inspection_timestamps.append(str(item["last_updated"]))

    total = len(drains_list)
    avg_blockage = round(sum(blocks_map.values()) / total, 1) if total else 0.0
    last_inspection = max(inspection_timestamps) if inspection_timestamps else None

    return {
        "file_loaded": file_loaded,
        "source_file": f"backend/data/{c.DRAIN_CONDITIONS_FILE}",
        "total_drains": total,
        "known_conditions": known_count,
        "assumed_conditions": assumed_count,
        "avg_blockage_pct": avg_blockage,
        "last_inspection_timestamp": last_inspection,
        "is_assumed": known_count == 0,
        "transparency_message": TRANSPARENCY_MSG,
        "blocks_map": blocks_map,
        "drains": drains_list,
    }
