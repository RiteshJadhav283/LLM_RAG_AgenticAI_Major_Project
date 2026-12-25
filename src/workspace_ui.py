"""Presentation of synthetic encounter facts in the Streamlit workspace."""
from datetime import datetime
from html import escape
from pathlib import Path
import re
import streamlit as st


def safe(value):
    return escape(str(value)) if value is not None else "—"


def local_time(value, date=False):
    if not value:
        return "Time unavailable"
    moment = datetime.fromisoformat(value)
    return moment.strftime("%d %b · %H:%M" if date else "%H:%M")


def style():
    st.html(Path(__file__).with_name("workspace.css"))


def masthead(nurse: dict | None = None):
    nurse_html = ""
    if nurse:
        nurse_html = (
            f'<span class="sc-nurse-pill">● {safe(nurse["display_name"])} '
            f'· {safe(nurse["badge_id"])}</span>'
        )
    st.html(
        f'<div class="sc-topbar"><div class="sc-brand"><span class="sc-mark" aria-hidden="true">✚</span>'
        f'<b>ShiftCare</b><span class="sc-brand-detail">Hospital Clinical Handoff</span></div>'
        f'<div>{nurse_html}</div></div>'
    )


from src.document import safety_banner_fields


def identity(patient):
    b = safety_banner_fields(patient)
    code_cls = "sc-badge-warn" if "DNR" in str(b["code_status"]).upper() or "Unverified" in str(b["code_status"]) else "sc-badge-ok"
    allergy_cls = "sc-badge-danger" if "unknown" in str(b["allergy_status"]).lower() else "sc-badge"
    iso_cls = "sc-badge-warn" if str(b["isolation_precautions"]) != "Standard" else "sc-badge"
    st.html(f"""<header class="sc-identity"><div class="sc-meta">
            <b>{safe(b['unit'])}</b> <span>·</span> Bed {safe(b['room_bed'])}
            <span>·</span> MRN {safe(b['mrn'])} <span>·</span> DOB {safe(b['dob'])} ({safe(b['sex'])})
            <span>·</span> Attending: {safe(b['attending_md'])}
            </div>
            <h1>{safe(b['name'])}</h1>
            <p>{safe(b['age'])} yrs <span>·</span> {safe(patient['admission_reason'])}
            <span>·</span> Encounter {safe(b['encounter_id'])}</p>
            <div class="sc-safety-strip">
            <span class="sc-badge {code_cls}">Code Status: {safe(b['code_status'])}</span>
            <span class="sc-badge {allergy_cls}">Allergies: {safe(b['allergy_status'])}</span>
            <span class="sc-badge {iso_cls}">Isolation: {safe(b['isolation_precautions'])}</span>
            </div>
            </header>""")


def sbar_cards(sbar: dict | None):
    if not sbar:
        return
    sev = sbar.get("illness_severity", "Watcher")
    sev_cls = "sc-badge-danger" if sev == "Unstable" else ("sc-badge-warn" if sev == "Watcher" else "sc-badge-ok")
    st.html(
        f'<div style="margin:.6rem 0 .2rem;"><span class="sc-badge {sev_cls}">Acuity / Severity: {safe(sev)}</span></div>'
        f'<div class="sc-sbar-grid">'
        f'<div class="sc-sbar-card"><h4>S · Situation</h4><p>{safe(sbar.get("situation"))}</p></div>'
        f'<div class="sc-sbar-card"><h4>B · Background</h4><p>{safe(sbar.get("background"))}</p></div>'
        f'<div class="sc-sbar-card"><h4>A · Assessment</h4><p>{safe(sbar.get("assessment"))}</p></div>'
        f'<div class="sc-sbar-card"><h4>R · Recommendation</h4><p>{safe(sbar.get("recommendation"))}</p></div>'
        f'</div>'
    )


def _narrative_blocks(narrative):
    """Add visual breathing room without changing the saved clinical text."""
    blocks = []
    for paragraph in re.split(r"\n\s*\n", narrative.strip()):
        lines = [line.strip() for line in paragraph.splitlines() if line.strip()]
        for line in lines:
            if line in {"Progress notes", "Active medications", "Recorded observations"} or (line.endswith(":") and len(line) < 60):
                blocks.append(f'<h4>{safe(line.rstrip(":"))}</h4>')
                continue
            # Older model drafts may contain the entire handoff in one paragraph.
            # Split at sentence boundaries for display; never rewrite the stored draft.
            sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", line)
            for start in range(0, len(sentences), 2):
                blocks.append(f'<p>{safe(" ".join(sentences[start:start + 2]))}</p>')
    return "".join(blocks) or "<p>No narrative available.</p>"


def handoff_preview(narrative, critical_items, followups, *, final=False):
    """Read-only rendering of the saved narrative and source-linked findings."""
    alerts = "".join(
        f'<li><strong>{safe(item["exact_alert_text"] or item["observation"])}</strong>'
        f'<small>Source: {safe(", ".join(item["source_references"]))}</small></li>'
        for item in critical_items
    ) or '<li>No source-reported critical lab alerts.</li>'
    pending = "".join(f'<li>{safe(label)}<small>Source: {safe(ref)}</small></li>'
                      for ref, label in followups) or '<li>None identified.</li>'
    status = "Reviewed handoff" if final else "Draft · requires clinician review"
    st.html(f'<article class="sc-handoff"><div class="sc-handoff-kicker">{status}</div>'
            f'<h2>Shift handoff</h2><section class="sc-handoff-body" aria-label="Handoff narrative">'
            f'<h3>Clinical narrative</h3>{_narrative_blocks(narrative)}</section>'
            f'<div class="sc-handoff-findings"><section aria-label="Source alerts">'
            f'<h3>Source alerts</h3><ul>{alerts}</ul></section>'
            f'<section aria-label="Follow-up items"><h3>Items for follow-up</h3>'
            f'<ul>{pending}</ul></section></div></article>')


def observations(patient):
    vitals = sorted(patient.get("vitals", []), key=lambda v: datetime.fromisoformat(v["recorded_at"]))
    first, last = vitals[:1], vitals[-1:]
    readings = first + last if len(vitals) > 1 else first
    headers = "".join(f'<th scope="col">{local_time(v["recorded_at"], True)}</th>' for v in readings)
    rows = []
    for label,key,unit in [("Oxygen saturation","oxygen_saturation_percent","%"),
                           ("Heart rate","heart_rate_bpm"," bpm"),("Temperature","temperature_c"," °C"),
                           ("Oxygen support","oxygen_support","")]:
        if any(key in v for v in readings):
            cells = "".join(f'<td>{safe(v[key])}{unit}</td>' if v.get(key) is not None else '<td>—</td>' for v in readings)
            rows.append(f'<tr><th scope="row">{label}</th>{cells}</tr>')
    if rows:
        st.html(f'<section class="sc-sheet"><h3>Shift observations</h3><div class="sc-scroll"><table>'
                f'<thead><tr><th scope="col">Measurement</th>{headers}</tr></thead>'
                f'<tbody>{"".join(rows)}</tbody></table></div></section>')
    else:
        st.write("No vital readings available for this encounter.")
    orders = [o for o in patient.get("pending_orders",[]) if o.get("status") == "pending"]
    order_lines = "".join(f'<div class="sc-order"><b>{safe(o["description"])}</b><small>'
                          f'Ordered {local_time(o.get("ordered_at"),True)}</small></div>' for o in orders)
    st.html(f'<section class="sc-orders"><h3>Pending orders</h3>{order_lines or "<p>None recorded.</p>"}</section>')
