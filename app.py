"""ShiftCare Streamlit application — clean, minimalistic clinical handoff UX."""
import json
from pathlib import Path
import streamlit as st

from src import service, workspace_ui as ui
from src.auth import NURSE_PROFILES, authenticate_nurse_badge
from src.document import compute_shift_delta, findings, followup_lines, pdf_bytes, unit_census
from src.guardrail_lab import example_draft
from src.guardrails import detect_conflicts, validate_guardrails

ROOT = Path(__file__).resolve().parent
st.set_page_config(page_title="ShiftCare | Clinical handoff", layout="wide")
records = {p.stem: json.loads(p.read_text()) for p in sorted((ROOT / "data/patients").glob("*.json"))}


def run(action, *args):
    try:
        return action(*args)
    except Exception as exc:
        st.error(f"{type(exc).__name__}: {exc}")
        return False


if "active_nurse" not in st.session_state:
    default_nurse = NURSE_PROFILES[0]
    st.session_state["active_nurse"] = {k: v for k, v in default_nurse.items() if k != "pin"}
active_nurse = st.session_state["active_nurse"]

ui.style()
ui.masthead(active_nurse)

picker, nurse_switch = st.columns([1.6, 1], vertical_alignment="center")
with picker:
    patient_id = st.selectbox(
        "Patient",
        list(records),
        key="selected_patient_id",
        label_visibility="collapsed",
        format_func=lambda k: f"{records[k].get('room_bed', '—')} · {records[k]['name']} ({records[k].get('mrn', k)})",
    )
with nurse_switch:
    profile_labels = {p["badge_id"]: f"{p['display_name']} ({p['badge_id']})" for p in NURSE_PROFILES}
    chosen_badge = st.selectbox(
        "Active nurse",
        list(profile_labels),
        index=list(profile_labels).index(active_nurse["badge_id"]) if active_nurse["badge_id"] in profile_labels else 0,
        format_func=lambda b: profile_labels[b],
        label_visibility="collapsed",
    )
    if chosen_badge != active_nurse["badge_id"]:
        prof = next(p for p in NURSE_PROFILES if p["badge_id"] == chosen_badge)
        st.session_state["active_nurse"] = {k: v for k, v in prof.items() if k != "pin"}
        st.rerun()

patient = records[patient_id]
ui.identity(patient)


def create_controls():
    mode = st.radio(
        "Draft generation",
        ["Local Llama 3.2 3B", "Demo template"],
        help="Local generation uses Ollama on this computer. Demo template uses the same source records.",
    )
    if st.button("Create handoff", type="primary", width="stretch"):
        with st.spinner("Preparing handoff…"):
            result = run(
                service.create,
                patient_id,
                patient["encounter_id"],
                "ollama" if mode == "Local Llama 3.2 3B" else "template",
            )
        if result:
            st.session_state["next_document"] = result["handoff_id"]
            st.rerun()


docs = service.documents(patient_id)
handoff_tab, census_tab, records_tab, login_tab = st.tabs([
    "Handoff", "Patient list", "Source & history", "Nurse login"
])

selected = None
with handoff_tab:
    if docs:
        by_id = {d["handoff_id"]: d for d in docs}
        pending = st.session_state.pop("next_document", None)
        if pending in by_id:
            st.session_state["document_" + patient_id] = pending

        choose, new_btn = st.columns([3, 1], vertical_alignment="center")
        with choose:
            hid = st.selectbox(
                "Saved handoff",
                list(by_id),
                key="document_" + patient_id,
                label_visibility="collapsed",
                format_func=lambda k: f"{'Reviewed' if by_id[k].get('handoff') else 'Draft'} · v{by_id[k]['version']} · {k[:8]}",
            )
        with new_btn:
            with st.popover("New handoff", width="stretch"):
                create_controls()

        selected = by_id[hid]
        version = selected["version"]
        prefix = f"{hid}-{version}"
        final = selected.get("handoff")

        if selected["model_metadata"].get("generation") == "template_fallback":
            st.warning("Local model unavailable — generated from verified structured template.")
        for conflict in detect_conflicts(selected["snapshot"]):
            st.warning(f"Source conflict ({conflict['category']}): {conflict['description']}")

        if final:
            text = final["narrative"] + "\n\nReviewed by " + selected["reviewer"]
            st.success(f"Finalized by {selected['reviewer']}")
            ui.handoff_preview(selected["narrative"], selected["critical_items"], findings(selected["snapshot"]), final=True)
            dl1, dl2 = st.columns(2)
            dl1.download_button("Download text", text, file_name=f"{hid}-v{version}.txt", width="stretch")
            dl2.download_button("Download PDF", pdf_bytes(text), file_name=f"{hid}-v{version}.pdf", mime="application/pdf", width="stretch")
        else:
            text = selected["draft"]
            st.caption("1. Read & edit draft   →   2. Check & save findings   →   3. Finalize or send to incoming RN")
            left, right = st.columns([1.45, 1], gap="large")

            with left:
                ui.handoff_preview(selected["narrative"], selected["critical_items"], findings(selected["snapshot"]))
                with st.expander("Edit handoff text"):
                    narrative = st.text_area("Handoff narrative", selected["narrative"], height=220, key=prefix + "edit")
                    dirty = narrative.strip() != selected["narrative"]
                    if st.button("Save edited version", disabled=not dirty):
                        if run(service.edit, hid, version, narrative) is not False:
                            st.rerun()
                    if dirty:
                        st.info("Save your edits before acknowledging or finalizing.")

                prior_final = next((d for d in docs if d.get("handoff") and d["handoff_id"] != hid), None)
                if prior_final:
                    delta = compute_shift_delta(prior_final["snapshot"], selected["snapshot"])
                    if delta["has_changes"]:
                        with st.expander("What changed since last handoff"):
                            for bucket in ("labs", "medications", "orders", "vitals", "notes"):
                                for line in delta[bucket]:
                                    st.write(f"- {line}")

                dl1, dl2 = st.columns(2)
                dl1.download_button("Download text", text, file_name=f"{hid}-v{version}.txt", width="stretch")
                dl2.download_button("Download PDF", pdf_bytes(text), file_name=f"{hid}-v{version}.pdf", mime="application/pdf", width="stretch")

            with right.container(key="review_actions", border=True):
                st.subheader("Sign-off checklist")
                reviewer = st.text_input("Reviewer name", value=active_nurse["display_name"], key=prefix + "actor").strip()
                checked = []
                saved = set(selected["acknowledgments"].get(reviewer, []))
                items = [(i["item_id"], i["exact_alert_text"] or i["observation"], ", ".join(i["source_references"])) for i in selected["critical_items"]]
                items += [(ref, label, ref) for ref, label in findings(selected["snapshot"])]

                if not items:
                    st.caption("No flagged alerts or pending items.")
                for item, label, refs in items:
                    if st.checkbox(label, value=item in saved, key=f"{prefix}:{reviewer}:{item}", help=f"Source: {refs}"):
                        checked.append(item)

                if st.button("Save item acknowledgments", disabled=dirty or not reviewer, width="stretch"):
                    if run(service.acknowledge, hid, version, reviewer, checked) is not False:
                        st.rerun()

                st.divider()
                overall = st.checkbox("I reviewed this saved handoff and its source records.", key=prefix + reviewer + "overall")
                ready_to_sign = not dirty and bool(reviewer) and overall and saved == service.required(selected) and set(checked) == saved

                if st.button("Finalize handoff", type="primary", disabled=not ready_to_sign, width="stretch"):
                    if run(lambda h, v, r, o: service.finalize(h, v, r, o, verify_freshness=True), hid, version, reviewer, overall) is not False:
                        st.rerun()

                if selected.get("lifecycle") == "pending_acceptance":
                    st.info(f"Signed off by {selected.get('outgoing_rn')}. Incoming RN co-sign:")
                    incoming_rn = st.text_input("Incoming RN name", key=prefix + "incoming_rn").strip()
                    if st.button("Accept & Co-sign", key=prefix + "accept_btn", disabled=not incoming_rn, width="stretch"):
                        if run(lambda h, v, r: service.accept_incoming(h, v, r, verify_freshness=True), hid, version, incoming_rn) is not False:
                            st.rerun()
                else:
                    if st.button("Or send to Incoming RN for co-sign", disabled=not ready_to_sign, width="stretch"):
                        if run(lambda h, v, r, o: service.signoff_outgoing(h, v, r, o, verify_freshness=True), hid, version, reviewer, overall) is not False:
                            st.rerun()
    else:
        with st.container(key="first_visit"):
            evidence, action = st.columns([1.65, 1], gap="large")
            with evidence:
                ui.observations(patient)
            with action.container(key="prepare", border=True):
                st.subheader("Prepare handoff")
                st.caption("Create a draft handoff from this patient's latest chart.")
                create_controls()

with census_tab:
    all_docs = {pid: service.documents(pid) for pid in records}
    census_rows = unit_census(records, all_docs)
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Patients", len(census_rows))
    k2.metric("Critical", sum(1 for r in census_rows if r["acuity"] == "Critical"))
    k3.metric("Pending Co-Sign", sum(1 for r in census_rows if r["status"] == "Pending Acceptance"))
    k4.metric("Completed", sum(1 for r in census_rows if r["status"] in {"Finalized", "Accepted"}))
    st.dataframe(
        [
            {
                "Acuity": r["acuity"],
                "Bed": r["room_bed"],
                "Patient": r["name"],
                "MRN": r["mrn"],
                "Reason": r["admission_reason"],
                "Code": r["code_status"],
                "Status": r["status"],
            }
            for r in census_rows
        ],
        hide_index=True,
        width="stretch",
    )

with records_tab:
    if selected:
        snap = selected["snapshot"]
        with st.expander("Clinical notes & chart data", expanded=True):
            for note in snap["notes"]:
                st.text(note["text"])
            st.json({"labs": snap["labs"], "medications": snap["medications"], "vitals": snap["vitals"], "orders": snap["orders"]})
    else:
        st.json(patient)

    with st.expander("Version history"):
        for doc in docs:
            st.caption(f"v{doc['version']} · {'Reviewed' if doc.get('handoff') else 'Draft'} · {doc['handoff_id'][:8]}")
            st.text(doc["handoff"]["narrative"] if doc.get("handoff") else doc["draft"])
            if doc["version"] > 1:
                diff_text = run(service.version_diff, doc["handoff_id"], doc["version"] - 1, doc["version"])
                if isinstance(diff_text, str) and diff_text.strip():
                    st.code(diff_text, language="diff")
        if not docs:
            st.caption("No saved handoffs yet.")

    with st.expander("Audit trail"):
        entries = run(service.audit)
        if isinstance(entries, list):
            rows = [e for e in entries if e["patient"] == patient_id]
            if rows:
                st.dataframe(rows, hide_index=True, width="stretch")
                st.download_button("Download audit (.jsonl)", "\n".join(json.dumps(r) for r in rows), file_name=f"{patient_id}-audit.jsonl")
            else:
                st.caption("No audit events yet.")

    if selected and not selected.get("handoff"):
        with st.expander("Developer: Test safety guardrails"):
            labs = selected["snapshot"]["labs"]
            source_followups = followup_lines(selected["snapshot"])
            critical_alerts = [lab["alert_text"] for lab in labs if str(lab.get("reported_flag", "")).lower() == "critical" and lab.get("alert_text")]
            cases = ["Complete saved draft", "Missing draft label", "Medication change instruction", "Fabricated citation"]
            if critical_alerts:
                cases.extend(["Missing critical alert", "Numeric value drift", "Negated critical alert"])
            if any(line.startswith("Pending: ") for line in source_followups):
                cases.append("Changed pending order")
            test_key = f"{selected['handoff_id']}-{selected['version']}guardrail_test"
            if test_key not in st.session_state:
                st.session_state[test_key] = selected["draft"]
            example = st.selectbox("Test case", cases, key=test_key + "_case")
            if st.button("Load example"):
                st.session_state[test_key] = example_draft(selected["draft"], labs, example, source_followups)
            candidate = st.text_area("Test draft text", key=test_key, height=200)
            if st.button("Run guardrail checks"):
                res = validate_guardrails(candidate, labs, required_followups=source_followups, snapshot=selected["snapshot"])
                st.success("All guardrail checks passed.") if res.passed else st.error("Guardrail rejected this draft.")

with login_tab:
    st.subheader("Hospital Badge Login")
    badge_in = st.text_input("Badge ID (e.g. RN-4412, RN-5108, CRN-2091)", key="badge_login_id")
    pin_in = st.text_input("PIN", type="password", key="badge_login_pin")
    if st.button("Sign in with badge", type="primary"):
        auth_res = run(authenticate_nurse_badge, badge_in, pin_in)
        if auth_res:
            st.session_state["active_nurse"] = {k: v for k, v in auth_res.items() if k != "token"}
            st.success(f"Signed in as {auth_res['display_name']}")
            st.rerun()
    st.dataframe(
        [{"Badge": p["badge_id"], "Name": p["display_name"], "Role": ", ".join(p["roles"]), "Shift": p["shift"], "Demo PIN": p["pin"]} for p in NURSE_PROFILES],
        hide_index=True,
        width="stretch",
    )
