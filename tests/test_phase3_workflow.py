import pytest

from src import service
from src.document import compute_shift_delta, safety_banner_fields, sbar_from_snapshot, unit_census


def test_safety_banner_and_sbar_structure(monkeypatch, tmp_path):
    monkeypatch.setenv("SHIFTCARE_DB", str(tmp_path / "p1.db"))
    doc = service.create("patient_002", "encounter_002", "template")
    banner = safety_banner_fields(doc["snapshot"]["demographics"])
    assert banner["mrn"] == "MRN-408219"
    assert "Code Status" not in banner["code_status"]
    sbar = sbar_from_snapshot(doc["snapshot"])
    assert sbar["illness_severity"] == "Unstable"
    assert "520" in sbar["assessment"]


def test_shift_delta_and_unit_census():
    prev = {
        "labs": [{"id": "lab_001", "test": "WBC", "value": 10.0, "unit": "10^9/L", "reported_flag": "normal"}],
        "medications": [{"id": "med_001", "name": "Med A"}],
        "orders": [{"id": "order_001", "description": "Chest X-ray"}],
        "vitals": {"vitals": [{"id": "vitals_001", "recorded_at": "2026-12-11T12:00:00+05:30"}]},
        "notes": [{"source": "note_001"}],
    }
    curr = {
        "labs": [
            {"id": "lab_001", "test": "WBC", "value": 14.2, "unit": "10^9/L", "reported_flag": "high"},
            {"id": "lab_002", "test": "Lactate", "value": 4.5, "unit": "mmol/L", "reported_flag": "critical"},
        ],
        "medications": [{"id": "med_002", "name": "Med B"}],
        "orders": [{"id": "order_002", "description": "Blood cultures"}],
        "vitals": {"vitals": [{"id": "vitals_001"}, {"id": "vitals_002", "recorded_at": "2026-12-11T18:00:00+05:30"}]},
        "notes": [{"source": "note_001"}, {"source": "note_002"}],
    }
    delta = compute_shift_delta(prev, curr)
    assert delta["has_changes"]
    assert len(delta["labs"]) == 2
    assert len(delta["medications"]) == 2
    assert len(delta["orders"]) == 2
    assert len(delta["vitals"]) == 1
    assert len(delta["notes"]) == 1

    records = {
        "patient_001": {"patient_id": "patient_001", "name": "Routine Pat", "allergy_status": "NKDA", "labs": [], "vitals": [], "pending_orders": []},
        "patient_002": {"patient_id": "patient_002", "name": "Crit Pat", "allergy_status": "NKDA", "labs": [{"reported_flag": "critical"}], "vitals": [], "pending_orders": []},
    }
    board = unit_census(records, {})
    assert [r["patient_id"] for r in board] == ["patient_002", "patient_001"]
    assert board[0]["acuity"] == "Critical"
    assert board[1]["acuity"] == "Routine"


def test_two_way_handoff_escalation_clarification_and_diff(monkeypatch, tmp_path):
    monkeypatch.setenv("SHIFTCARE_DB", str(tmp_path / "twoway.db"))
    doc = service.create("patient_002", "encounter_002", "template")
    hid = doc["handoff_id"]
    items = sorted(service.required(doc))
    service.acknowledge(hid, 1, "RN Outgoing", items)

    # Read-back escalation required when require_escalations=True
    with pytest.raises(ValueError, match="Read-back escalation required"):
        service.signoff_outgoing(hid, 1, "RN Outgoing", True, require_escalations=True)

    service.record_escalation(hid, 1, "RN Outgoing", "critical_002", "Dr. Patel", "Phone", True, "Insulin ordered")
    state = service.signoff_outgoing(hid, 1, "RN Outgoing", True, require_escalations=True)
    assert state["lifecycle"] == "pending_acceptance"

    # Same RN cannot accept without Charge RN override
    with pytest.raises(ValueError, match="Incoming nurse must be different"):
        service.accept_incoming(hid, 1, "RN Outgoing")

    # Incoming RN requests clarification -> edit -> diff -> re-ack -> outgoing sign-off -> incoming accept
    clarified = service.request_clarification(hid, 1, "RN Incoming", "Please confirm last insulin time.")
    assert clarified["lifecycle"] == "clarification_requested"

    service.edit(hid, 1, doc["narrative"] + "\n\nLast insulin time confirmed with pharmacy.", edited_by="RN Outgoing", edit_reason="Clarification response")
    diff = service.version_diff(hid, 1, 2)
    assert "+Last insulin time confirmed with pharmacy." in diff

    service.acknowledge(hid, 2, "RN Outgoing", items)
    service.signoff_outgoing(hid, 2, "RN Outgoing", True, require_escalations=True)
    accepted = service.accept_incoming(hid, 2, "RN Incoming")
    assert accepted["lifecycle"] == "accepted"
    assert accepted["handoff"]["handoff_lifecycle"] == "accepted"
    assert accepted["handoff"]["outgoing_rn"] == "RN Outgoing"
    assert accepted["handoff"]["incoming_rn"] == "RN Incoming"
    assert len(accepted["handoff"]["escalations"]) == 1

    actions = [e["action"] for e in service.audit()]
    for expected in ("created", "escalated", "signed_off_outgoing", "clarification_requested", "revised", "accepted_incoming"):
        assert expected in actions
