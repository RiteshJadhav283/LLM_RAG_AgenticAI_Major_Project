"""Build the editable narrative separately from read-only, source-linked findings."""
from io import BytesIO
from pathlib import Path
import textwrap

from PIL import Image, ImageDraw, ImageFont
from src.guardrails import DRAFT_HEADER


def findings(snapshot):
    rows = []
    for lab in snapshot["labs"]:
        if lab.get("reported_flag") in {"high", "low"}:
            rows.append((lab["id"], f"{lab['test']}: {lab['value']} {lab['unit']} ({lab['reported_flag']})"))
    for order in snapshot["orders"]:
        rows.append((order["id"], "Pending: " + order["description"]))
    demo = snapshot["demographics"]
    if "unknown" in demo.get("allergy_status", "unknown").lower():
        rows.append((demo["patient_id"], "Allergy history requires verification"))
    vitals = snapshot["vitals"]["vitals"]
    if snapshot["vitals"]["changes"].get("oxygen_saturation_percent", 0) < 0:
        rows.append((vitals[0]["id"] + "/" + vitals[-1]["id"],
                     f"Recorded SpO2 changed from {vitals[0]['oxygen_saturation_percent']}% to {vitals[-1]['oxygen_saturation_percent']}%"))
    return rows


def followup_lines(snapshot):
    """Canonical source-linked lines used in the handoff and its validator."""
    return [f"{label} [{ref}]" for ref, label in findings(snapshot)]


def factual_summary(snapshot):
    demo = snapshot["demographics"]
    lines = [demo.get("admission_reason", "Admission reason not specified"), "", "Progress notes"]
    for note in snapshot["notes"]:
        lines.append(note["text"].partition("\n\n")[2].strip() + " [" + note["source"] + "]")
    lines.extend(["", "Active medications"])
    lines.extend([m["name"] + " [" + m["id"] + "]" for m in snapshot["medications"]] or ["None listed."])
    lines.append("\nRecorded observations")
    for lab in snapshot["labs"]:
        lines.append(f"{lab['test']}: {lab['value']} {lab['unit']} [{lab['id']}]")
    for vital in snapshot["vitals"]["vitals"]:
        values = [f"{label} {vital[key]} {unit}" for key,label,unit in (
            ("heart_rate_bpm","HR","bpm"),("oxygen_saturation_percent","SpO2","%"),
            ("temperature_c","temperature","°C")) if key in vital]
        lines.append(f"{vital.get('recorded_at', 'Time unavailable')} · {', '.join(values)} [{vital['id']}]")
    return "\n".join(lines)


def render_document(state, narrative, final=False):
    demo = state["snapshot"]["demographics"]
    lines = ["Reviewed handoff" if final else DRAFT_HEADER,
             f"{demo['name']} | {state['patient_id']} | {state['encounter_id']}",
             f"Snapshot time: {demo.get('handoff_at', 'unknown')}", "", narrative.strip(), "", "Source alerts"]
    for item in state["critical_items"]:
        lines.extend([item["exact_alert_text"] or item["observation"], "Source: " + ", ".join(item["source_references"])])
    if not state["critical_items"]:
        lines.append("No source-reported critical lab alerts.")
    lines.append("\nItems for follow-up")
    lines.extend(followup_lines(state["snapshot"]) or ["None identified."])
    return "\n".join(lines)


def safety_banner_fields(record_or_demo: dict) -> dict:
    """Extract deterministic patient safety banner fields with safe defaults."""
    pid = record_or_demo.get("patient_id", "unknown")
    suffix = pid.split("_")[-1] if "_" in pid else pid
    return {
        "patient_id": pid,
        "encounter_id": record_or_demo.get("encounter_id", "unknown"),
        "name": record_or_demo.get("name", "Unknown Patient"),
        "mrn": record_or_demo.get("mrn") or f"MRN-{suffix.upper()}",
        "dob": record_or_demo.get("dob") or "—",
        "sex": record_or_demo.get("sex") or "—",
        "age": record_or_demo.get("age", "—"),
        "room_bed": record_or_demo.get("room_bed") or "Unassigned",
        "unit": record_or_demo.get("unit") or "General Medicine",
        "attending_md": record_or_demo.get("attending_md") or "Unassigned",
        "code_status": record_or_demo.get("code_status") or "Unverified — confirm",
        "allergy_status": record_or_demo.get("allergy_status") or "Unknown; requires verification",
        "isolation_precautions": record_or_demo.get("isolation_precautions") or "Standard",
    }


def sbar_from_snapshot(snapshot: dict) -> dict:
    """Build a structured SBAR summary dict deterministically from an encounter snapshot."""
    demo = snapshot.get("demographics", {})
    has_critical = any(str(l.get("reported_flag", "")).lower() == "critical" for l in snapshot.get("labs", []))
    spo2_drop = snapshot.get("vitals", {}).get("changes", {}).get("oxygen_saturation_percent", 0) < 0
    severity = "Unstable" if has_critical else ("Watcher" if spo2_drop else "Stable")

    notes_lines = [
        n["text"].partition("\n\n")[2].strip() + f" [{n['source']}]"
        for n in snapshot.get("notes", [])
    ]
    meds_lines = [f"{m['name']} [{m['id']}]" for m in snapshot.get("medications", [])]
    lab_lines = [f"{l['test']}: {l['value']} {l['unit']} [{l['id']}]" for l in snapshot.get("labs", [])]
    vital_lines = []
    for vital in snapshot.get("vitals", {}).get("vitals", []):
        vals = [
            f"{label} {vital[key]} {unit}"
            for key, label, unit in (
                ("heart_rate_bpm", "HR", "bpm"),
                ("oxygen_saturation_percent", "SpO2", "%"),
                ("temperature_c", "temperature", "°C"),
            )
            if key in vital
        ]
        vital_lines.append(f"{vital.get('recorded_at', 'Time unavailable')} · {', '.join(vals)} [{vital['id']}]")

    recs = followup_lines(snapshot) or ["Continue routine monitoring and verify pending items."]
    return {
        "illness_severity": severity,
        "situation": f"{demo.get('admission_reason', 'Admission under evaluation')} ({demo.get('name', 'Patient')}).",
        "background": "\n".join(notes_lines) or "No progress notes recorded.",
        "assessment": "\n".join(["Active medications:"] + (meds_lines or ["None listed."]) + ["Observations:"] + lab_lines + vital_lines),
        "recommendation": "\n".join(recs),
    }


def compute_shift_delta(prev_snapshot: dict, curr_snapshot: dict) -> dict:
    """Compute structured clinical changes between a prior accepted snapshot and the current snapshot."""
    prev_labs = {l["id"]: l for l in prev_snapshot.get("labs", []) if "id" in l}
    curr_labs = {l["id"]: l for l in curr_snapshot.get("labs", []) if "id" in l}
    lab_changes = []
    for lid, lab in curr_labs.items():
        if lid not in prev_labs:
            lab_changes.append(f"New lab: {lab['test']} {lab['value']} {lab['unit']} [{lid}]")
        elif prev_labs[lid].get("value") != lab.get("value") or prev_labs[lid].get("reported_flag") != lab.get("reported_flag"):
            lab_changes.append(
                f"Updated lab: {lab['test']} {prev_labs[lid].get('value')} -> {lab['value']} {lab['unit']} [{lid}]"
            )

    prev_meds = {m["id"]: m for m in prev_snapshot.get("medications", []) if "id" in m}
    curr_meds = {m["id"]: m for m in curr_snapshot.get("medications", []) if "id" in m}
    med_changes = [f"Started: {m['name']} [{mid}]" for mid, m in curr_meds.items() if mid not in prev_meds]
    med_changes += [f"Stopped/inactive: {m['name']} [{mid}]" for mid, m in prev_meds.items() if mid not in curr_meds]

    prev_orders = {o["id"]: o for o in prev_snapshot.get("orders", []) if "id" in o}
    curr_orders = {o["id"]: o for o in curr_snapshot.get("orders", []) if "id" in o}
    order_changes = [f"New pending order: {o['description']} [{oid}]" for oid, o in curr_orders.items() if oid not in prev_orders]
    order_changes += [f"Resolved/removed order: {o['description']} [{oid}]" for oid, o in prev_orders.items() if oid not in curr_orders]

    prev_vitals = {v["id"] for v in prev_snapshot.get("vitals", {}).get("vitals", []) if "id" in v}
    curr_vitals = [v for v in curr_snapshot.get("vitals", {}).get("vitals", []) if v.get("id") not in prev_vitals]
    vital_changes = [f"New vital reading at {v.get('recorded_at', 'unknown')} [{v['id']}]" for v in curr_vitals]

    prev_notes = {n["source"] for n in prev_snapshot.get("notes", []) if "source" in n}
    note_changes = [f"New progress note [{n['source']}]" for n in curr_snapshot.get("notes", []) if n.get("source") not in prev_notes]

    all_changes = lab_changes + med_changes + order_changes + vital_changes + note_changes
    return {
        "has_changes": bool(all_changes),
        "labs": lab_changes,
        "medications": med_changes,
        "orders": order_changes,
        "vitals": vital_changes,
        "notes": note_changes,
    }


def unit_census(records: dict[str, dict], docs_by_patient: dict[str, list[dict]]) -> list[dict]:
    """Build an acuity-sorted unit shift board across all synthetic encounters."""
    rows = []
    for pid, rec in records.items():
        docs = docs_by_patient.get(pid, [])
        latest = docs[0] if docs else None
        has_critical = any(str(l.get("reported_flag", "")).lower() == "critical" for l in rec.get("labs", []))
        has_abnormal = any(str(l.get("reported_flag", "")).lower() in {"high", "low"} for l in rec.get("labs", []))
        unknown_allergy = "unknown" in str(rec.get("allergy_status", "unknown")).lower()
        vitals = sorted(rec.get("vitals", []), key=lambda v: v.get("recorded_at", ""))
        spo2_drop = (
            len(vitals) > 1
            and isinstance(vitals[0].get("oxygen_saturation_percent"), (int, float))
            and isinstance(vitals[-1].get("oxygen_saturation_percent"), (int, float))
            and vitals[-1]["oxygen_saturation_percent"] - vitals[0]["oxygen_saturation_percent"] <= -3
        )
        if has_critical or spo2_drop:
            acuity, acuity_rank = "Critical", 0
        elif has_abnormal or unknown_allergy or rec.get("pending_orders"):
            acuity, acuity_rank = "Attention", 1
        else:
            acuity, acuity_rank = "Routine", 2

        if not latest:
            status = "Not Started"
        elif latest.get("handoff"):
            lifecycle = latest.get("lifecycle") or ("accepted" if latest.get("incoming_rn") else "finalized")
            status = "Accepted" if lifecycle == "accepted" else "Finalized"
        else:
            lifecycle = latest.get("lifecycle", "draft")
            status = {
                "pending_acceptance": "Pending Acceptance",
                "clarification_requested": "Clarification Requested",
            }.get(lifecycle, f"Draft v{latest['version']}")

        banner = safety_banner_fields(rec)
        rows.append({
            "acuity_rank": acuity_rank,
            "acuity": acuity,
            "patient_id": pid,
            "room_bed": banner["room_bed"],
            "unit": banner["unit"],
            "name": banner["name"],
            "mrn": banner["mrn"],
            "encounter_id": rec.get("encounter_id", ""),
            "admission_reason": rec.get("admission_reason", ""),
            "attending_md": banner["attending_md"],
            "code_status": banner["code_status"],
            "allergy_status": banner["allergy_status"],
            "pending_orders_count": len([o for o in rec.get("pending_orders", []) if o.get("status") == "pending"]),
            "status": status,
        })
    return sorted(rows, key=lambda r: (r["acuity_rank"], r["patient_id"]))


def _pdf_escape(line: str) -> str:
    """Normalize and escape a text line for PDF Type1 Helvetica WinAnsiEncoding."""
    normalized = (
        line.replace("°", " deg ")
        .replace("·", "-")
        .replace("—", "--")
        .replace("–", "-")
        .replace("…", "...")
    )
    ascii_safe = normalized.encode("latin-1", errors="replace").decode("latin-1")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def pdf_bytes(text: str) -> bytes:
    """Render a searchable, text-layer PDF 1.4 document with wrapped lines and page numbers."""
    wrapped = [
        part
        for line in text.splitlines()
        for part in (textwrap.wrap(line, 88, replace_whitespace=False) or [""])
    ] or [""]
    lines_per_page = 46
    page_chunks = [wrapped[i : i + lines_per_page] for i in range(0, len(wrapped), lines_per_page)]
    total_pages = len(page_chunks)

    objects: list[bytes] = []
    # 1: Catalog, 2: Pages, 3: Helvetica, 4: Helvetica-Bold
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    kids_refs = " ".join(f"{5 + idx * 2} 0 R" for idx in range(total_pages))
    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids_refs}] /Count {total_pages} >>\nendobj\n".encode("ascii"))
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    objects.append(b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n")

    for idx, chunk in enumerate(page_chunks):
        page_obj_id = 5 + idx * 2
        content_obj_id = page_obj_id + 1
        stream_lines = [
            "BT",
            "/F2 11 Tf",
            "50 755 Td",
            "(ShiftCare  |  Clinical Handoff Record) Tj",
            "/F1 10 Tf",
            "0 -26 Td",
        ]
        for line in chunk:
            stream_lines.append(f"({_pdf_escape(line)}) Tj")
            stream_lines.append("0 -14 Td")
        stream_lines.extend([
            "ET",
            "BT",
            "/F1 9 Tf",
            "50 36 Td",
            f"(Page {idx + 1} of {total_pages}) Tj",
            "ET",
        ])
        stream_bytes = "\n".join(stream_lines).encode("latin-1")
        objects.append(
            f"{page_obj_id} 0 obj\n"
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            f"/Contents {content_obj_id} 0 R >>\nendobj\n".encode("ascii")
        )
        objects.append(
            f"{content_obj_id} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)
