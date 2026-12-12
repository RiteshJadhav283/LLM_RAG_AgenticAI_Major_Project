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


def masthead():
    st.html('<div class="sc-brand"><span class="sc-mark" aria-hidden="true">✚</span>'
            '<b>ShiftCare</b><span class="sc-brand-detail">Clinical handoff</span></div>')


def identity(patient):
    st.html(f"""<header class="sc-identity"><div class="sc-meta">Synthetic encounter
            <span> / </span>{safe(patient['encounter_id'])}</div>
            <h1>{safe(patient['name'])}</h1>
            <p>{safe(patient['age'])} years <span>·</span> {safe(patient['admission_reason'])}</p>
            </header>""")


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
