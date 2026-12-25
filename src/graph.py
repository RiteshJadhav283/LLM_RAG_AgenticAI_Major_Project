"""Checkpointed synthetic handoff workflow. MemorySaver is process-local only."""
import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from typing import TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt
from src.checkpoint import SQLiteCheckpointSaver
from src.retrieval import load_snapshot
from src.document import render_document, factual_summary, findings, followup_lines
from src.drafting import PROMPT_VERSION, generate_narrative_with_resilience
from src.audit import append_audit_entry
from src.guardrails import DRAFT_HEADER, RULESET_VERSION, validate_guardrails
from src.schemas import AuditEntry, CriticalItem, HandoffDoc, PendingItem
from src.telemetry import inc, observe_latency


class HandoffState(TypedDict, total=False):
    narrative: str
    mode: str
    managed: bool
    patient_id: str
    encounter_id: str
    handoff_id: str
    workflow_id: str
    version: int
    snapshot_id: str
    snapshot: dict
    labs: list[dict]
    medications: list[dict]
    vitals: dict
    critical_items: list[dict]
    draft: str
    model_metadata: dict
    review: dict
    guardrails: dict
    handoff: dict


def ingest_notes(state: HandoffState) -> dict:
    args = {'patient_id': state['patient_id'], 'encounter_id': state['encounter_id']}
    snapshot = load_snapshot.invoke(args)
    digest = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
    return {'snapshot': snapshot, 'snapshot_id': digest,
            'handoff_id': state.get('handoff_id') or str(uuid.uuid4()),
            'workflow_id': state.get('workflow_id') or str(uuid.uuid4()), 'version': state.get('version', 1)}


def extract_labs(state: HandoffState) -> dict:
    labs = state['snapshot']['labs']
    items = []
    for lab in labs:
        if str(lab.get('reported_flag', '')).lower() != 'critical':
            continue
        lab_id = lab['id']
        item = CriticalItem(item_id=lab_id.replace('lab_', 'critical_', 1), version=1,
            category='lab', source_references=[lab_id],
            observation=f"{lab['test']}: {lab['value']} {lab['unit']}",
            source_reported_severity='critical', exact_alert_text=lab.get('alert_text'))
        items.append(item.model_dump())
    return {'labs': labs, 'critical_items': items}


def extract_meds(state: HandoffState) -> dict:
    return {'medications': state['snapshot']['medications']}


def extract_vitals(state: HandoffState) -> dict:
    return {'vitals': state['snapshot']['vitals']}


def draft_summary(state: HandoffState) -> dict:
    snapshot = state["snapshot"]
    mode = state.get("mode") or ("template" if os.getenv("SHIFTCARE_OFFLINE") == "1" else "ollama")
    required_followups = followup_lines(snapshot)
    if mode == "template":
        narrative = factual_summary(snapshot)
        model_metadata = {
            "model": "fixed template",
            "generation": "template",
            "fallback_reason": None,
            "prompt_version": PROMPT_VERSION,
            "guardrail_ruleset": RULESET_VERSION,
        }
    else:
        def _validate_candidate(candidate_narrative: str) -> tuple[bool, str]:
            candidate_doc = render_document(state, candidate_narrative)
            res = validate_guardrails(
                candidate_doc,
                snapshot["labs"],
                required_followups=required_followups,
                snapshot=snapshot,
            )
            if res.passed:
                return True, ""
            reasons = (
                res.missing_alerts
                + res.missing_followups
                + res.invalid_citations
                + res.numeric_drift_issues
                + res.negation_conflicts
                + res.medication_advice_matches
            )
            return False, "; ".join(reasons) or "Draft failed guardrail validation."

        generated = generate_narrative_with_resilience(snapshot, validator_fn=_validate_candidate)
        narrative = generated["narrative"]
        model_metadata = generated["model_metadata"]
        if model_metadata.get("generation") == "template_fallback":
            inc("shiftcare_llm_fallback_total")
        if model_metadata.get("latency_ms"):
            observe_latency(float(model_metadata["latency_ms"]))

    draft = render_document(state, narrative)
    res = validate_guardrails(draft, snapshot["labs"], required_followups=required_followups, snapshot=snapshot)
    if not narrative or not res.passed:
        inc("shiftcare_guardrail_failures_total", {"stage": "draft"})
        raise ValueError("Draft did not pass validation. Inspect records and regenerate.")
    inc("shiftcare_drafts_created_total", {"generation": model_metadata.get("generation", mode)})
    return {"narrative": narrative, "draft": draft, "model_metadata": model_metadata}


def critical_item_review(state: HandoffState) -> dict:
    required = {i['item_id'] for i in state['critical_items']}
    followups = {ref for ref, _ in findings(state["snapshot"])} if state.get("managed") else set()
    while True:
        response = interrupt({'handoff_id': state['handoff_id'], 'version': state['version'],
            'snapshot_id': state['snapshot_id'], 'draft': state['draft'],
            'critical_items': state['critical_items'], 'requires_overall_review': True})
        if (isinstance(response, dict) and isinstance(response.get('reviewer'), str)
            and response['reviewer'].strip() and response.get('overall_reviewed') is True
            and isinstance(response.get('acknowledged_item_ids'), list)
            and all(isinstance(i, str) for i in response['acknowledged_item_ids'])
            and set(response['acknowledged_item_ids']) == required
            and set(response.get("followups", [])) == followups
            and response.get('handoff_id') == state['handoff_id']
            and response.get('version') == state['version']
            and response.get('snapshot_id') == state['snapshot_id']):
            return {'review': response}


def verify_guardrails(state: HandoffState) -> dict:
    snapshot = state['snapshot']
    return {'guardrails': validate_guardrails(state['draft'], snapshot['labs'],
                                            required_followups=followup_lines(snapshot),
                                            snapshot=snapshot).model_dump()}


def final_handoff(state: HandoffState) -> dict:
    if not state['guardrails']['passed']:
        return {}
    doc = HandoffDoc(handoff_id=state['handoff_id'], version=state['version'],
        patient_id=state['patient_id'], encounter_id=state['encounter_id'], snapshot_id=state['snapshot_id'],
        status='final', summary=state['narrative'], narrative=render_document(state, state['narrative'], final=True),
        critical_items=[CriticalItem.model_validate(item) for item in state['critical_items']],
        pending_items=[PendingItem(item_id=order['id'], description=order['description'],
                                   source=order['id'], status=order['status']) for order in state['snapshot']['orders']],
        acknowledgment_status='complete', acknowledged_item_ids=state['review']['acknowledged_item_ids'],
        model_metadata=state['model_metadata'], prompt_metadata={'version': 'shiftcare-v1'})
    if state.get("managed"):
        return {"handoff": doc.model_dump(mode="json")}
    reviewer = state['review']['reviewer'].strip()
    for item in state['critical_items']:
        append_audit_entry(AuditEntry(event_id=str(uuid.uuid4()), workflow_id=state['workflow_id'],
            handoff_id=state['handoff_id'], version=state['version'], actor=reviewer,
            action='acknowledge', timestamp=datetime.now(timezone.utc), item_id=item['item_id'], item_version=item['version']))
    append_audit_entry(AuditEntry(event_id=str(uuid.uuid4()), workflow_id=state['workflow_id'],
        handoff_id=state['handoff_id'], version=state['version'], actor=reviewer,
        action='finalize', timestamp=datetime.now(timezone.utc)))
    return {'handoff': doc.model_dump(mode='json')}


def build_graph(checkpointer=None, *, resume_review=False):
    graph = StateGraph(HandoffState)
    for node in (ingest_notes, extract_labs, extract_meds, extract_vitals, draft_summary,
                 critical_item_review, verify_guardrails, final_handoff):
        graph.add_node(node.__name__, node)
    graph.add_edge(START, 'critical_item_review' if resume_review else 'ingest_notes')
    for name in ('extract_labs', 'extract_meds', 'extract_vitals'):
        graph.add_edge('ingest_notes', name)
    graph.add_edge(['extract_labs', 'extract_meds', 'extract_vitals'], 'draft_summary')
    graph.add_edge('draft_summary', 'critical_item_review')
    graph.add_edge('critical_item_review', 'verify_guardrails')
    graph.add_edge('verify_guardrails', 'final_handoff')
    graph.add_edge('final_handoff', END)
    if checkpointer is None:
        checkpointer = SQLiteCheckpointSaver() if os.getenv("SHIFTCARE_DB") else MemorySaver()
    return graph.compile(checkpointer=checkpointer)
