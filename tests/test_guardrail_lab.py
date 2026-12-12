from src.guardrail_lab import example_draft
from src.document import followup_lines, render_document
from src.guardrails import DRAFT_HEADER, validate_guardrails


def test_unsaved_examples_trigger_independent_guardrails():
    labs = [{"reported_flag": "critical", "alert_text": "CRITICAL: Lactate 5.2 mmol/L"}]
    saved = DRAFT_HEADER + "\n\nPatient 003.\n\nCRITICAL: Lactate 5.2 mmol/L"
    assert validate_guardrails(example_draft(saved, labs, "Complete saved draft"), labs).passed

    no_label = validate_guardrails(example_draft(saved, labs, "Missing draft label"), labs)
    assert not no_label.draft_header_passed and no_label.alert_preservation_passed

    no_alert = validate_guardrails(example_draft(saved, labs, "Missing critical alert"), labs)
    assert no_alert.draft_header_passed and not no_alert.alert_preservation_passed

    advice = validate_guardrails(example_draft(saved, labs, "Medication change instruction"), labs)
    assert not advice.medication_advice_passed and advice.alert_preservation_passed


def test_empty_draft_and_no_critical_alert_are_distinct():
    no_alerts = validate_guardrails("", [])
    assert not no_alerts.passed and not no_alerts.content_present_passed
    assert no_alerts.alert_preservation_passed and no_alerts.medication_advice_passed

    critical = [{"reported_flag": "critical", "alert_text": "CRITICAL: Lactate 5.2 mmol/L"}]
    empty_with_alert = validate_guardrails("", critical)
    assert not empty_with_alert.passed and not empty_with_alert.alert_preservation_passed
    assert empty_with_alert.missing_alerts == ["CRITICAL: Lactate 5.2 mmol/L"]


def test_changed_pending_order_with_same_source_id_is_rejected():
    snapshot = {
        "demographics": {"name": "Demo Patient One", "patient_id": "patient_001", "allergy_status": "confirmed"},
        "labs": [], "orders": [{"id": "order_001", "description": "Chest X-ray report"}],
        "vitals": {"vitals": [], "changes": {}},
    }
    original = render_document({"snapshot": snapshot, "patient_id": "patient_001",
                                "encounter_id": "encounter_001", "critical_items": []}, "Fever and cough.")
    required = followup_lines(snapshot)
    assert validate_guardrails(original, [], required_followups=required).passed
    changed = original.replace("Pending: Chest X-ray report [order_001]",
                               "Pending: Chest blood test report [order_001]")
    result = validate_guardrails(changed, [], required_followups=required)
    assert not result.passed and not result.followup_preservation_passed
    assert result.missing_followups == ["Pending: Chest X-ray report [order_001]"]
