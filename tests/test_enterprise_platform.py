from starlette.testclient import TestClient

from src.api import app
from src.auth import issue_token
from src.checkpoint import SQLiteCheckpointSaver
from src.fhir import from_fhir_bundle, to_fhir_composition
from src.rag import chunk_notes, retrieve_relevant_chunks


def test_sqlite_checkpoint_saver_persists_across_instances(tmp_path):
    db = tmp_path / "ckpt.db"
    saver1 = SQLiteCheckpointSaver(db)
    cfg = {"configurable": {"thread_id": "t-1", "checkpoint_ns": ""}}
    ckpt = {"v": 1, "id": "c-1", "ts": "2026-12-25T00:00:00Z", "channel_values": {"k": "v"}, "channel_versions": {}, "versions_seen": {}, "pending_sends": []}
    saver1.put(cfg, ckpt, {"step": 1}, {})
    saver1.put_writes({**cfg, "configurable": {**cfg["configurable"], "checkpoint_id": "c-1"}}, [("ch", 42)], "task-1")

    saver2 = SQLiteCheckpointSaver(db)
    loaded = saver2.get_tuple(cfg)
    assert loaded is not None
    assert loaded.checkpoint["id"] == "c-1"
    assert loaded.checkpoint["channel_values"] == {"k": "v"}
    assert loaded.pending_writes[0][1:] == ("ch", 42)


def test_multi_note_temporal_rag_retrieval():
    notes = [
        {
            "source": "note_001",
            "text": "Header\nRecorded at: 2026-12-24T08:00:00+05:30\n\nSubjective: Mild cough.\nAssessment: Stable.",
        },
        {
            "source": "note_002",
            "text": "Header\nRecorded at: 2026-12-25T06:00:00+05:30\n\nAssessment: Glucose spiked to 520 mg/dL, insulin started.",
        },
    ]
    chunks = chunk_notes(notes)
    assert len(chunks) >= 2
    ranked = retrieve_relevant_chunks(notes, "glucose insulin", top_k=2)
    assert ranked[0]["note_id"] == "note_002"
    assert ranked[0]["chunk_id"].startswith("note_002#c")


def test_fhir_r4_bundle_to_snapshot_and_composition_writeback():
    bundle = {
        "resourceType": "Bundle",
        "entry": [
            {"resource": {"resourceType": "Patient", "id": "p100", "name": [{"given": ["Jane"], "family": "Doe"}], "identifier": [{"value": "MRN-100"}]}},
            {"resource": {"resourceType": "Encounter", "id": "e100", "reasonCode": [{"text": "Sepsis evaluation"}]}},
            {"resource": {"resourceType": "AllergyIntolerance", "code": {"text": "Penicillin"}}},
            {"resource": {"resourceType": "Observation", "id": "obs1", "category": [{"coding": [{"code": "laboratory"}]}],
                          "code": {"text": "Lactate"}, "valueQuantity": {"value": 5.1, "unit": "mmol/L"},
                          "interpretation": [{"coding": [{"code": "HH"}]}]}},
            {"resource": {"resourceType": "MedicationRequest", "id": "m1", "status": "active", "medicationCodeableConcept": {"text": "Ceftriaxone"}}},
            {"resource": {"resourceType": "ServiceRequest", "id": "s1", "status": "active", "code": {"text": "Blood cultures"}}},
        ],
    }
    snap = from_fhir_bundle(bundle)
    assert snap["demographics"]["mrn"] == "MRN-100"
    assert snap["demographics"]["allergy_status"] == "Penicillin"
    assert snap["labs"][0]["reported_flag"] == "critical"
    assert snap["labs"][0]["alert_text"] == "CRITICAL: Lactate 5.1 mmol/L"

    comp = to_fhir_composition({
        "handoff_id": "h1", "version": 1, "patient_id": "p100", "encounter_id": "e100",
        "snapshot_id": "s1", "status": "final", "narrative": "Reviewed narrative",
        "critical_items": [{"observation": "Lactate: 5.1 mmol/L"}], "pending_items": [{"description": "Blood cultures"}],
        "outgoing_rn": "RN One", "incoming_rn": "RN Two",
    })
    assert comp["resourceType"] == "Composition"
    assert comp["attester"][0]["party"]["display"] == "RN Two"


def test_starlette_api_end_to_end_rbac_and_exports(monkeypatch, tmp_path):
    monkeypatch.setenv("SHIFTCARE_DB", str(tmp_path / "api.db"))
    rn_out = issue_token("u1", "RN Outgoing", ["RN"], ["unit_medsurg_1"])
    rn_in = issue_token("u2", "RN Incoming", ["RN"], ["unit_medsurg_1"])
    auditor = issue_token("u3", "Auditor", ["Compliance_Auditor"], [])

    client = TestClient(app)
    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 200
    assert client.get("/api/v1/census").status_code == 401
    assert client.get("/api/v1/census", headers={"Authorization": f"Bearer {rn_out}"}).status_code == 200

    # Unit isolation enforced unless break-the-glass reason provided
    assert client.get("/api/v1/census?unit_id=icu_2", headers={"Authorization": f"Bearer {rn_out}"}).status_code == 403
    assert client.get(
        "/api/v1/census?unit_id=icu_2&break_the_glass=true&reason=Code+blue+coverage",
        headers={"Authorization": f"Bearer {rn_out}"},
    ).status_code == 200

    # Compliance auditor cannot create handoffs
    assert client.post(
        "/api/v1/handoffs",
        headers={"Authorization": f"Bearer {auditor}"},
        json={"patient_id": "patient_002", "encounter_id": "encounter_002"},
    ).status_code == 403

    # Full two-way API flow with idempotency
    created = client.post(
        "/api/v1/handoffs",
        headers={"Authorization": f"Bearer {rn_out}", "Idempotency-Key": "idem-1"},
        json={"patient_id": "patient_002", "encounter_id": "encounter_002", "mode": "template"},
    )
    assert created.status_code == 201
    doc = created.json()
    hid = doc["handoff_id"]

    # Idempotent replay returns existing draft
    replay = client.post(
        "/api/v1/handoffs",
        headers={"Authorization": f"Bearer {rn_out}", "Idempotency-Key": "idem-1"},
        json={"patient_id": "patient_002", "encounter_id": "encounter_002", "mode": "template"},
    )
    assert replay.status_code == 200 and replay.json()["handoff_id"] == hid

    # RAG query over encounter notes
    rag_res = client.post(
        "/api/v1/rag/query",
        headers={"Authorization": f"Bearer {rn_out}"},
        json={"handoff_id": hid, "query": "glucose"},
    )
    assert rag_res.status_code == 200 and rag_res.json()["chunks"]

    # Acknowledge, sign off outgoing, accept incoming
    from src import service
    req_items = sorted(service.required(doc))
    assert client.post(
        f"/api/v1/handoffs/{hid}/acknowledgments",
        headers={"Authorization": f"Bearer {rn_out}"},
        json={"expected_version": 1, "items": req_items},
    ).status_code == 200

    assert client.post(
        f"/api/v1/handoffs/{hid}/signoff",
        headers={"Authorization": f"Bearer {rn_out}"},
        json={"expected_version": 1, "overall_reviewed": True},
    ).status_code == 200

    accepted = client.post(
        f"/api/v1/handoffs/{hid}/accept",
        headers={"Authorization": f"Bearer {rn_in}"},
        json={"expected_version": 1},
    )
    assert accepted.status_code == 200
    assert accepted.json()["handoff"]["handoff_lifecycle"] == "accepted"

    # Exports: searchable PDF + FHIR Composition
    pdf_resp = client.get(f"/api/v1/handoffs/{hid}/export?format=pdf", headers={"Authorization": f"Bearer {rn_in}"})
    assert pdf_resp.status_code == 200 and pdf_resp.content.startswith(b"%PDF-1.4")

    fhir_resp = client.get(f"/api/v1/handoffs/{hid}/export?format=fhir", headers={"Authorization": f"Bearer {rn_in}"})
    assert fhir_resp.status_code == 200 and fhir_resp.json()["resourceType"] == "Composition"

    # Prometheus metrics + SMART launch
    assert "shiftcare_handoff_accept_total" in client.get("/metrics").text
    assert client.get("/smart/launch").status_code == 200


def test_nurse_badge_login_and_hospital_patient_records():
    import json
    from pathlib import Path
    import pytest
    from src.auth import authenticate_nurse_badge

    session = authenticate_nurse_badge("RN-4412", "1234")
    assert session["display_name"] == "Priya Deshmukh, RN, BSN"
    assert "token" in session

    with pytest.raises(ValueError, match="Invalid hospital badge"):
        authenticate_nurse_badge("RN-4412", "0000")

    client = TestClient(app)
    resp = client.post("/api/v1/auth/login", json={"badge_id": "CRN-2091", "pin": "2091"})
    assert resp.status_code == 200 and resp.json()["roles"] == ["Charge_RN", "RN"]
    assert client.get("/api/v1/auth/profiles").status_code == 200

    p1 = json.loads(Path("data/patients/patient_001.json").read_text())
    for required_key in ("mrn", "dob", "sex", "room_bed", "unit", "attending_md", "code_status", "isolation_precautions"):
        assert required_key in p1 and p1[required_key]

