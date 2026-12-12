"""LangChain tools for scoped notes and structured observations."""
from datetime import datetime
from langchain_core.tools import tool


@tool
def retrieve_notes(patient_id: str, encounter_id: str) -> list[dict]:
    """Read original encounter notes through the filesystem MCP server."""
    import asyncio
    import re
    from src.retrieval import request
    if not re.fullmatch(r"patient_[0-9]{3}", patient_id):
        raise ValueError("Invalid patient ID")
    result = asyncio.run(request("mcp_servers.notes_server", "read_encounter_notes",
                                 {"patient_id": patient_id, "encounter_id": encounter_id}))
    return result["notes"]


@tool
def lookup_labs(record: dict) -> list[dict]:
    """Return all reported labs from the selected encounter snapshot."""
    return record["labs"]


@tool
def read_medications(record: dict) -> list[dict]:
    """Return recorded active medications in this encounter."""
    return [row for row in record["medications"] if row["status"] == "active"]


@tool
def analyze_vital_trends(record: dict) -> dict:
    """Compare first and last measurements in timestamp order."""
    vitals = sorted(record["vitals"], key=lambda row: datetime.fromisoformat(row["recorded_at"]))
    changes = {}
    if len(vitals) > 1:
        for key in ("temperature_c", "heart_rate_bpm", "oxygen_saturation_percent"):
            if all(type(row.get(key)) in (int, float) for row in (vitals[0], vitals[-1])):
                changes[key] = round(vitals[-1][key] - vitals[0][key], 2)
    return {"vitals": vitals, "changes": changes}
