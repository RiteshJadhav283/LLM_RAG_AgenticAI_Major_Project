"""HL7 FHIR R4 normalization adapter and Composition write-back builder."""
from datetime import datetime, timezone
import uuid


def from_fhir_bundle(bundle: dict) -> dict:
    """Normalize an HL7 FHIR R4 Bundle into ShiftCare's canonical encounter snapshot."""
    if bundle.get("resourceType") != "Bundle":
        raise ValueError("Expected a FHIR R4 Bundle resource")

    entries = [e.get("resource", {}) for e in bundle.get("entry", []) if isinstance(e, dict)]
    patient = next((r for r in entries if r.get("resourceType") == "Patient"), None)
    encounter = next((r for r in entries if r.get("resourceType") == "Encounter"), None)
    if not patient or not encounter:
        raise ValueError("FHIR Bundle must contain Patient and Encounter resources")

    names = patient.get("name", [{}])
    given = " ".join(names[0].get("given", []))
    family = names[0].get("family", "")
    full_name = f"{given} {family}".strip() or "Unknown Patient"

    mrn = next(
        (ident.get("value") for ident in patient.get("identifier", []) if ident.get("value")),
        f"MRN-{patient.get('id', '000')}",
    )
    allergies = [
        r.get("code", {}).get("text", "Unspecified allergen")
        for r in entries
        if r.get("resourceType") == "AllergyIntolerance"
    ]
    allergy_status = ", ".join(allergies) if allergies else "Unknown; requires verification"

    labs = []
    vitals = []
    for obs in entries:
        if obs.get("resourceType") != "Observation":
            continue
        cats = [c.get("coding", [{}])[0].get("code", "") for c in obs.get("category", [])]
        if "laboratory" in cats:
            vq = obs.get("valueQuantity", {})
            interp = obs.get("interpretation", [{}])[0].get("coding", [{}])[0].get("code", "normal").lower()
            flag = "critical" if interp in {"hh", "ll", "aa", "critical"} else ("high" if interp == "h" else ("low" if interp == "l" else "normal"))
            test_name = obs.get("code", {}).get("text") or obs.get("code", {}).get("coding", [{}])[0].get("display", "Lab")
            lab_entry = {
                "id": f"lab_{obs['id']}",
                "test": test_name,
                "value": vq.get("value"),
                "unit": vq.get("unit", ""),
                "reported_flag": flag,
                "collected_at": obs.get("effectiveDateTime", ""),
            }
            if flag == "critical":
                lab_entry["alert_text"] = f"CRITICAL: {test_name} {vq.get('value')} {vq.get('unit', '')}".strip()
            labs.append(lab_entry)
        elif "vital-signs" in cats:
            vq = obs.get("valueQuantity", {})
            code_txt = (obs.get("code", {}).get("text") or "").lower()
            v_row = {"id": f"vitals_{obs['id']}", "recorded_at": obs.get("effectiveDateTime", "")}
            if "heart" in code_txt or "hr" in code_txt:
                v_row["heart_rate_bpm"] = vq.get("value")
            elif "spo2" in code_txt or "oxygen" in code_txt:
                v_row["oxygen_saturation_percent"] = vq.get("value")
            elif "temp" in code_txt:
                v_row["temperature_c"] = vq.get("value")
            vitals.append(v_row)

    medications = []
    for med in entries:
        if med.get("resourceType") == "MedicationRequest" and med.get("status") == "active":
            med_name = med.get("medicationCodeableConcept", {}).get("text", "Medication")
            medications.append({"id": f"medication_{med['id']}", "name": med_name, "status": "active"})

    orders = []
    for srv in entries:
        if srv.get("resourceType") == "ServiceRequest" and srv.get("status") == "active":
            orders.append({
                "id": f"order_{srv['id']}",
                "description": srv.get("code", {}).get("text", "Pending order"),
                "status": "pending",
            })

    notes = []
    for doc in entries:
        if doc.get("resourceType") == "DocumentReference":
            text = doc.get("description") or doc.get("content", [{}])[0].get("attachment", {}).get("title", "")
            notes.append({"source": f"note_{doc['id']}", "text": text})

    reason = encounter.get("reasonCode", [{}])[0].get("text", "Clinical evaluation")
    return {
        "demographics": {
            "patient_id": patient.get("id", "unknown"),
            "encounter_id": encounter.get("id", "unknown"),
            "name": full_name,
            "mrn": mrn,
            "admission_reason": reason,
            "allergy_status": allergy_status,
            "code_status": "Unverified",
            "handoff_at": datetime.now(timezone.utc).isoformat(),
        },
        "notes": notes,
        "labs": labs,
        "vitals": {"vitals": vitals, "changes": {}},
        "medications": medications,
        "orders": orders,
    }


def to_fhir_composition(handoff_doc: dict) -> dict:
    """Serialize a finalized ShiftCare HandoffDoc as an HL7 FHIR R4 Composition resource."""
    return {
        "resourceType": "Composition",
        "id": handoff_doc["handoff_id"],
        "status": "final" if handoff_doc.get("status") == "final" else "preliminary",
        "type": {
            "coding": [{"system": "http://loinc.org", "code": "28651-8", "display": "Nurse Transfer note"}]
        },
        "subject": {"reference": f"Patient/{handoff_doc['patient_id']}"},
        "encounter": {"reference": f"Encounter/{handoff_doc['encounter_id']}"},
        "date": datetime.now(timezone.utc).isoformat(),
        "author": [{"display": handoff_doc.get("outgoing_rn") or "ShiftCare Clinician"}],
        "attester": (
            [{"mode": "official", "party": {"display": handoff_doc["incoming_rn"]}}]
            if handoff_doc.get("incoming_rn")
            else []
        ),
        "title": "Clinical Shift Handoff (SBAR)",
        "section": [
            {
                "title": "Clinical Narrative",
                "text": {"status": "generated", "div": f"<div>{handoff_doc['narrative']}</div>"},
            },
            {
                "title": "Critical Alerts",
                "entry": [{"display": item.get("exact_alert_text") or item["observation"]} for item in handoff_doc.get("critical_items", [])],
            },
            {
                "title": "Pending Items",
                "entry": [{"display": item["description"]} for item in handoff_doc.get("pending_items", [])],
            },
        ],
        "identifier": {"system": "urn:shiftcare:handoff", "value": f"{handoff_doc['handoff_id']}:v{handoff_doc['version']}"},
        "meta": {"tag": [{"code": str(uuid.uuid5(uuid.NAMESPACE_DNS, handoff_doc["snapshot_id"]))}]},
    }
