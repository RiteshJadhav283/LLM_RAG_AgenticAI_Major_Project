"""Read-only MCP access to patient- and encounter-scoped synthetic records."""

import json
import re
from pathlib import Path

from mcp.server.mcpserver import MCPServer

DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "patients"
mcp = MCPServer("Synthetic EHR")


def _patient(patient_id: str, encounter_id: str) -> dict:
    if not re.fullmatch(r"patient_[0-9]{3}", patient_id):
        raise ValueError("Invalid patient ID")
    path = DATA_DIR / f"{patient_id}.json"
    if path.resolve().parent != DATA_DIR.resolve() or not path.is_file():
        raise ValueError("Patient not found")
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("synthetic") is not True or record.get("patient_id") != patient_id or record.get("encounter_id") != encounter_id:
        raise ValueError("Patient or encounter identity mismatch")
    return record


def _section(patient_id: str, encounter_id: str, key: str) -> dict:
    record = _patient(patient_id, encounter_id)
    if key not in record:
        raise ValueError(f"Source section unavailable: {key}")
    return {"patient_id": patient_id, "encounter_id": encounter_id, key: record[key]}


@mcp.tool()
def get_patient_demographics(patient_id: str, encounter_id: str) -> dict:
    record = _patient(patient_id, encounter_id)
    return {key: value for key, value in record.items() if key not in {"labs", "vitals", "medications", "pending_orders"}}


@mcp.tool()
def get_lab_results(patient_id: str, encounter_id: str) -> dict:
    return _section(patient_id, encounter_id, "labs")


@mcp.tool()
def get_vital_trends(patient_id: str, encounter_id: str) -> dict:
    return _section(patient_id, encounter_id, "vitals")


@mcp.tool()
def get_active_medications(patient_id: str, encounter_id: str) -> dict:
    result = _section(patient_id, encounter_id, "medications")
    result["medications"] = [m for m in result["medications"] if m.get("status") == "active"]
    return result


@mcp.tool()
def get_pending_orders(patient_id: str, encounter_id: str) -> dict:
    result = _section(patient_id, encounter_id, "pending_orders")
    result["pending_orders"] = [o for o in result["pending_orders"] if o.get("status") == "pending"]
    return result


@mcp.tool()
def read_encounter(patient_id: str, encounter_id: str) -> dict:
    """Retrieve a consistent structured snapshot in one file read."""
    record = _patient(patient_id, encounter_id)
    for key in ("labs", "medications", "vitals", "pending_orders"):
        if not isinstance(record.get(key), list):
            raise ValueError(f"Missing source section: {key}")
    return record


if __name__ == "__main__":
    mcp.run()
