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
    lines = [demo["admission_reason"], "", "Progress notes"]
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
        lines.append(f"{vital['recorded_at']} · {', '.join(values)} [{vital['id']}]")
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


def pdf_bytes(text):
    # Pillow supplies an embedded font fallback on machines without a system font.
    fonts = [Path("/System/Library/Fonts/Supplemental/Arial.ttf"),
             Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")]
    font = next((ImageFont.truetype(str(path), 18) for path in fonts if path.exists()), ImageFont.load_default(size=18))
    lines = [part for line in text.splitlines() for part in (textwrap.wrap(line, 75, replace_whitespace=False) or [""])]
    pages = []
    for start in range(0, len(lines), 44):
        page = Image.new("RGB", (960, 1344), "white")
        draw = ImageDraw.Draw(page)
        draw.text((55, 32), "ShiftCare   /   Synthetic educational record", font=font, fill="#0f766e")
        for i, line in enumerate(lines[start:start+44]):
            draw.text((55, 85 + i*26), line, font=font, fill="#172633")
        draw.text((55, 1280), str(len(pages)+1), font=font, fill="#52636c")
        pages.append(page)
    output = BytesIO()
    pages[0].save(output, "PDF", save_all=True, append_images=pages[1:], resolution=116)
    return output.getvalue()
