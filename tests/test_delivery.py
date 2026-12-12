import pytest
from src import service
from src.document import pdf_bytes
from src.guardrails import DRAFT_HEADER


def test_resume_edit_finalize_and_export(monkeypatch,tmp_path):
    monkeypatch.setenv("SHIFTCARE_DB",str(tmp_path/"demo.db"))
    doc = service.create("patient_002","encounter_002","template")
    hid = doc["handoff_id"]
    items = sorted(service.required(doc))
    service.acknowledge(hid,1,"Demo",items)
    service.edit(hid,1,"Updated synthetic observations.")
    with pytest.raises(ValueError):
        service.finalize(hid,1,"Demo",True)
    with pytest.raises(ValueError):
        service.finalize(hid,2,"Demo",True)
    saved, = service.documents("patient_002")
    assert saved["draft"].startswith(DRAFT_HEADER)
    assert saved["acknowledgments"] == {}
    service.acknowledge(hid,2,"Demo",items)
    service.finalize(hid,2,"Demo",True)
    with pytest.raises(ValueError):
        service.finalize(hid,2,"Demo",True)
    saved, = service.documents("patient_002")
    assert saved["handoff"]["status"] == "final"
    assert "CRITICAL: Glucose 520 mg/dL" in saved["handoff"]["narrative"]
    assert pdf_bytes(saved["handoff"]["narrative"]).startswith(b"%PDF")
    assert [e["action"] for e in service.audit()].count("finalized") == 1
