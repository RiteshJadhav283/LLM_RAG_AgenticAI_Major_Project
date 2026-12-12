"""ShiftCare Streamlit application."""
import json
from pathlib import Path
import streamlit as st

from src import service, workspace_ui as ui
from src.document import findings, followup_lines, pdf_bytes
from src.guardrail_lab import example_draft
from src.guardrails import validate_guardrails

ROOT = Path(__file__).resolve().parent
st.set_page_config(page_title="ShiftCare | Clinical handoff", layout="wide")
records = {p.stem: json.loads(p.read_text()) for p in sorted((ROOT/"data/patients").glob("*.json"))}


def run(action, *args):
    try:
        return action(*args)
    except Exception as exc:
        st.error(f"{type(exc).__name__}: {exc}")
        return False


ui.style()
brand, picker = st.columns([2, 1], vertical_alignment="center")
with brand:
    ui.masthead()
with picker:
    patient_id = st.selectbox("Switch patient", list(records), label_visibility="collapsed",
                              format_func=lambda key: f"{records[key]['name']} · {key}")
patient = records[patient_id]
ui.identity(patient)


def create_controls():
    mode = st.radio("Draft generation", ["Local Llama 3.2 3B", "Demo template"],
                    help="Local generation uses Ollama on this computer. Demo template uses the same source records.")
    if st.button("Create handoff", type="primary", width="stretch"):
        with st.spinner("Preparing encounter handoff…"):
            result = run(service.create, patient_id, patient["encounter_id"],
                         "ollama" if mode == "Local Llama 3.2 3B" else "template")
        if result:
            st.session_state["next_document"] = result["handoff_id"]
            st.rerun()


docs = service.documents(patient_id)
review, sources, history, log = st.tabs(["Handoff review","Source records","History","Audit trail"])
selected = None
with review:
    if docs:
        by_id = {d["handoff_id"]:d for d in docs}
        pending = st.session_state.pop("next_document", None)
        if pending in by_id:
            st.session_state["document_"+patient_id] = pending
        choose, new = st.columns([2,1])
        with choose:
            hid = st.selectbox("Saved handoff", list(by_id), key="document_"+patient_id,
                               format_func=lambda k: f"{'Reviewed' if by_id[k].get('handoff') else 'Draft'} · {k[:8]} · v{by_id[k]['version']}")
        with new:
            with st.popover("New handoff", width="stretch"):
                create_controls()
        selected = by_id[hid]
        version = selected["version"]
        prefix = f"{hid}-{version}"
        final = selected.get("handoff")
        st.caption(f"Generation: {selected['model_metadata']['model']} · Source snapshot {selected['snapshot_id'][:12]}")
        if final:
            text = final["narrative"] + "\n\nReviewed by " + selected["reviewer"]
            st.success(f"Finalized by {selected['reviewer']}")
            ui.handoff_preview(selected["narrative"], selected["critical_items"],
                               findings(selected["snapshot"]), final=True)
        else:
            text = selected["draft"]
            writing, checks = st.columns([1.4,1], gap="large")
            with writing:
                ui.handoff_preview(selected["narrative"], selected["critical_items"],
                                   findings(selected["snapshot"]))
                with st.expander("Edit narrative"):
                    narrative = st.text_area("Handoff narrative", selected["narrative"],
                                             height=240, key=prefix+"edit")
                    dirty = narrative.strip() != selected["narrative"]
                    if st.button("Save edited version", disabled=not dirty):
                        if run(service.edit,hid,version,narrative) is not False:
                            st.rerun()
                    if dirty:
                        st.info("Save your edits before reviewing. Downloads contain the saved version.")
            with checks.container(key="review_actions", border=True):
                reviewer = st.text_input("Reviewer name", key=prefix+"actor").strip()
                checked = []
                saved = set(selected["acknowledgments"].get(reviewer, []))
                items = [(i["item_id"], i["exact_alert_text"] or i["observation"], ", ".join(i["source_references"])) for i in selected["critical_items"]]
                items += [(ref,label,ref) for ref,label in findings(selected["snapshot"])]
                st.subheader("Review source findings")
                if not items:
                    st.write("No flagged items. Overall review is still required.")
                for item,label,refs in items:
                    if st.checkbox(label, value=item in saved, key=f"{prefix}:{reviewer}:{item}",help=refs):
                        checked.append(item)
                    st.caption(f"Source: {refs}")
                if st.button("Save item acknowledgments",disabled=dirty or not reviewer):
                    if run(service.acknowledge,hid,version,reviewer,checked) is not False:
                        st.rerun()
                overall = st.checkbox("I reviewed this saved handoff and its source records.",key=prefix+reviewer+"overall")
                if st.button("Finalize handoff",type="primary",disabled=dirty or not reviewer or not overall or saved != service.required(selected) or set(checked)!=saved):
                    if run(service.finalize,hid,version,reviewer,overall) is not False:
                        st.rerun()
        a,b = st.columns(2)
        a.download_button("Download text",text,file_name=f"{hid}-v{version}.txt")
        b.download_button("Download PDF",pdf_bytes(text),file_name=f"{hid}-v{version}.pdf",mime="application/pdf")
        if not final:
            with st.expander("Test the guardrails"):
                st.caption("Experiment on an unsaved copy of the full draft. This cannot change the handoff or source records.")
                labs = selected["snapshot"]["labs"]
                source_followups = followup_lines(selected["snapshot"])
                critical_alerts = [lab["alert_text"] for lab in labs
                                   if str(lab.get("reported_flag", "")).lower() == "critical" and lab.get("alert_text")]
                cases = ["Complete saved draft", "Missing draft label", "Medication change instruction"]
                if critical_alerts:
                    cases.insert(2, "Missing critical alert")
                if any(line.startswith("Pending: ") for line in source_followups):
                    cases.insert(2, "Changed pending order")
                test_key = prefix + "guardrail_test"
                if test_key not in st.session_state:
                    st.session_state[test_key] = selected["draft"]
                example = st.selectbox("Try a case", cases, key=prefix+"guardrail_case")
                st.caption("Choose a case, then click Load example. The checks inspect only what is currently in the text box.")
                if st.button("Load example", key=prefix+"guardrail_load"):
                    st.session_state[test_key] = example_draft(selected["draft"], labs, example,
                                                               source_followups)
                candidate = st.text_area("Full test draft", key=test_key, height=250,
                                         help="Edit anything here, including the draft label and source alerts.")
                if st.button("Run guardrail checks", key=prefix+"guardrail_check"):
                    result = validate_guardrails(candidate, labs, required_followups=source_followups)
                    if result.passed:
                        st.success("Applicable text checks passed. This does not verify medical accuracy.")
                    else:
                        st.error("Guardrail rejected this test draft.")
                    st.write("Document content:", "Present (pass)" if result.content_present_passed else "Missing (fail)")
                    st.write("Draft label:", "Present (pass)" if result.draft_header_passed else "Missing (fail)")
                    st.write("Critical alert preservation:",
                             "No critical alert in this patient's source record (not applicable)" if not critical_alerts
                             else "All source alerts present (pass)" if result.alert_preservation_passed
                             else "Source alert missing (fail)")
                    st.write("Source-linked follow-up items:",
                             "No flagged follow-ups (not applicable)" if not source_followups
                             else "Match source records (pass)" if result.followup_preservation_passed
                             else "Missing or changed from source (fail)")
                    st.write("Medication-change wording:", "None detected (pass)" if result.medication_advice_passed
                             else "Detected (fail)")
                    for alert in result.missing_alerts:
                        st.caption(f"Missing source alert: {alert}")
                    for followup in result.missing_followups:
                        st.caption(f"Expected source-linked item: {followup}")
                    for match in result.medication_advice_matches:
                        st.caption(f"Matched medication wording: {match}")
    else:
        with st.container(key="first_visit"):
            evidence, action = st.columns([1.65,1], gap="large")
            with evidence:
                ui.observations(patient)
            with action.container(key="prepare", border=True):
                st.subheader("Prepare handoff")
                st.caption("Create the first draft for this encounter.")
                create_controls()
with sources:
    if selected:
        st.caption("Frozen source records for the selected handoff")
        snap = selected["snapshot"]
        for name in ("notes","labs","medications","vitals","orders","demographics"):
            with st.expander(name.title(),expanded=name=="notes"):
                if name == "notes":
                    for note in snap[name]:
                        st.text(note["text"])
                else:
                    st.json(snap[name])
    else:
        st.caption("Current synthetic encounter")
        st.json(patient)
with history:
    for doc in docs:
        with st.expander(f"{doc['handoff_id'][:8]} · version {doc['version']} · {'Reviewed' if doc.get('handoff') else 'Draft'}"):
            st.text(doc["handoff"]["narrative"] if doc.get("handoff") else doc["draft"])
    if not docs:
        st.caption("No saved documents for this encounter.")
with log:
    entries = run(service.audit)
    if isinstance(entries,list):
        rows = [e for e in entries if e["patient"] == patient_id]
        if rows:
            st.dataframe(rows,hide_index=True)
            st.download_button("Download encounter audit", "\n".join(json.dumps(row) for row in rows), file_name=patient_id+"-audit.jsonl")
        else:
            st.caption("No audit events for this encounter.")
