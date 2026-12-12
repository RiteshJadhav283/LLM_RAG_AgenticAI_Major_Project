"""Read-only filesystem MCP server limited to the synthetic notes directory."""
import re
from datetime import datetime
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from src.schemas import Note

ROOT = Path(__file__).resolve().parents[1] / "data" / "notes"
mcp = MCPServer("ShiftCare note filesystem")


@mcp.tool()
def read_encounter_notes(patient_id: str, encounter_id: str) -> dict:
    """Read original progress notes for one synthetic encounter."""
    if not re.fullmatch(r"patient_[0-9]{3}", patient_id):
        raise ValueError("Invalid patient ID")
    directory = (ROOT / patient_id).resolve()
    if directory.parent != ROOT.resolve():
        raise ValueError("Invalid note directory")
    notes = []
    for path in sorted(directory.glob("*.txt")):
        if path.resolve().parent != directory:
            raise ValueError("Invalid note path")
        text = path.read_text(encoding="utf-8")
        header = text.partition("\n\n")[0]
        fields = dict(line.split(": ", 1) for line in header.splitlines() if ": " in line)
        if fields.get("Patient ID") != patient_id or fields.get("Encounter ID") != encounter_id:
            raise ValueError("Note identity mismatch")
        note = Note(note_id=fields["Note ID"], patient_id=patient_id, encounter_id=encounter_id,
                    author=fields.get("Author/source", "Unknown"), source=path.name,
                    timestamp=datetime.fromisoformat(fields["Recorded at"]), original_text=text)
        notes.append({"source": note.note_id, "text": note.original_text})
    if not notes:
        raise ValueError("No notes available")
    return {"notes": notes}


if __name__ == "__main__":
    mcp.run()
