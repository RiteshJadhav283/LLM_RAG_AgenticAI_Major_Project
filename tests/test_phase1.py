import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.schemas import AuditEntry, CriticalItem, HandoffDoc, Note, PendingItem
from mcp_servers import ehr_server

ROOT = Path(__file__).resolve().parents[1]


def test_schemas_are_strict_and_require_aware_timestamps():
    now = datetime.now(timezone.utc)
    note = Note(note_id="n", patient_id="p", encounter_id="e", author="a", source="s", timestamp=now, original_text="text")
    item = CriticalItem(item_id="i", version=1, category="lab", source_references=["lab"], observation="observation")
    PendingItem(item_id="p", description="result", source="order", status="pending", timing=now)
    HandoffDoc(handoff_id="h", version=1, patient_id="p", encounter_id="e", snapshot_id="s",
               status="draft", summary="summary", narrative="draft text", critical_items=[item],
               pending_items=[], acknowledgment_status="pending", acknowledged_item_ids=[],
               model_metadata={}, prompt_metadata={})
    AuditEntry(event_id="e", workflow_id="w", handoff_id="h", version=1, actor="a", action="review", timestamp=now)
    with pytest.raises(ValidationError):
        Note(**{**note.model_dump(), "timestamp": datetime.now()})
    with pytest.raises(ValidationError):
        CriticalItem(**{**item.model_dump(), "version": "1"})
    with pytest.raises(ValidationError):
        Note(**{**note.model_dump(), "unexpected": True})


def test_patient_fixtures_and_ground_truth():
    paths = sorted((ROOT / "data/patients").glob("patient_*.json"))
    assert [p.stem for p in paths] == [f"patient_{i:03d}" for i in range(1, 16)]
    truth = json.loads((ROOT / "data/eval/ground_truth.json").read_text())
    assert set(truth["patients"]) == {p.stem for p in paths}
    for path in paths:
        record = json.loads(path.read_text())
        case = truth["patients"][path.stem]
        assert record["patient_id"] == path.stem
        assert case["encounter_id"] == record["encounter_id"]
        assert (ROOT / "data/notes" / path.stem / "progress_001.txt").is_file()
        alerts = [lab["alert_text"] for lab in record["labs"] if lab.get("reported_flag") == "critical" and "alert_text" in lab]
        assert case["expected_verbatim_lab_alerts"] == alerts
        for data in case["critical_items"]:
            item = CriticalItem.model_validate(data)
            assert item.exact_alert_text in alerts
            assert item.source_references[0] in {lab["id"] for lab in record["labs"]}
        assert len(case["critical_items"]) == len(alerts)


def test_ehr_tools_scope_and_filter():
    pid, encounter = "patient_002", "encounter_002"
    assert ehr_server.get_patient_demographics(pid, encounter)["patient_id"] == pid
    assert ehr_server.get_lab_results(pid, encounter)["labs"]
    assert ehr_server.get_vital_trends(pid, encounter)["vitals"]
    assert all(x["status"] == "active" for x in ehr_server.get_active_medications(pid, encounter)["medications"])
    assert all(x["status"] == "pending" for x in ehr_server.get_pending_orders(pid, encounter)["pending_orders"])
    with pytest.raises(ValueError):
        ehr_server.get_lab_results(pid, "encounter_003")
    with pytest.raises(ValueError):
        ehr_server.get_lab_results("../patient_002", encounter)
