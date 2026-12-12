import json
from datetime import datetime, timezone

import pytest
from langgraph.types import Command

from src.audit import append_audit_entry
from src.guardrails import DRAFT_HEADER, validate_guardrails
from src.graph import build_graph
from src.schemas import AuditEntry
from src.tools import retrieve_notes


def test_guardrails():
    labs = [{'reported_flag': 'critical', 'alert_text': 'CRITICAL: K 6.7'},
            {'reported_flag': 'high', 'alert_text': 'not critical'}]
    assert validate_guardrails(DRAFT_HEADER + '\nCRITICAL: K 6.7', labs).passed
    assert not validate_guardrails('CRITICAL: K 6.7', labs).draft_header_passed
    assert validate_guardrails(DRAFT_HEADER, labs).missing_alerts == ['CRITICAL: K 6.7']
    for advice in ['Increase the medication dose', 'Stop the drug', 'The dose should be decreased', 'start insulin at 10 mg']:
        assert not validate_guardrails(DRAFT_HEADER + '\n' + advice, []).medication_advice_passed


def test_audit_append(tmp_path):
    path = tmp_path / 'audit.jsonl'
    entry = AuditEntry(event_id='e', workflow_id='w', handoff_id='h', version=1,
                       actor='reviewer', action='acknowledge', item_id='i', timestamp=datetime.now(timezone.utc))
    append_audit_entry(entry, path)
    append_audit_entry(entry.model_copy(update={'event_id': 'e2'}), path)
    records = [json.loads(line) for line in path.read_text().splitlines()]
    assert [r['event_id'] for r in records] == ['e', 'e2']
    assert records[0]['item_id'] == 'i'


def test_note_scope():
    with pytest.raises(ValueError):
        retrieve_notes.invoke({'patient_id': '../patient_001', 'encounter_id': 'encounter_001'})


def test_review_interrupt_requires_each_item_and_overall(monkeypatch, tmp_path):
    import src.graph as graph_module
    monkeypatch.setenv('SHIFTCARE_OFFLINE', '1')
    monkeypatch.setattr(graph_module, 'append_audit_entry', lambda entry: append_audit_entry(entry, tmp_path / 'audit.jsonl'))
    graph = build_graph()
    config = {'configurable': {'thread_id': 'test'}}
    state = graph.invoke({'patient_id': 'patient_002', 'encounter_id': 'encounter_002'}, config)
    assert '__interrupt__' in state and 'handoff' not in state
    response = {'reviewer': 'Clinician', 'overall_reviewed': True, 'acknowledged_item_ids': [],
                'handoff_id': state['handoff_id'], 'version': state['version'], 'snapshot_id': state['snapshot_id']}
    pending = graph.invoke(Command(resume=response), config)
    assert '__interrupt__' in pending and 'handoff' not in pending
    response['acknowledged_item_ids'] = [i['item_id'] for i in state['critical_items']]
    finished = graph.invoke(Command(resume=response), config)
    assert finished['handoff']['status'] == 'final'
    assert 'CRITICAL: Glucose 520 mg/dL' in finished['handoff']['narrative']
    assert len((tmp_path / 'audit.jsonl').read_text().splitlines()) == 2


def test_empty_critical_list_still_requires_overall_review(monkeypatch, tmp_path):
    import src.graph as graph_module
    monkeypatch.setenv('SHIFTCARE_OFFLINE', '1')
    monkeypatch.setattr(graph_module, 'append_audit_entry', lambda entry: append_audit_entry(entry, tmp_path / 'audit.jsonl'))
    graph = build_graph()
    config = {'configurable': {'thread_id': 'empty'}}
    state = graph.invoke({'patient_id': 'patient_001', 'encounter_id': 'encounter_001'}, config)
    assert '__interrupt__' in state and not state['critical_items']
    response = {'reviewer': 'Clinician', 'overall_reviewed': False, 'acknowledged_item_ids': [],
                'handoff_id': state['handoff_id'], 'version': state['version'], 'snapshot_id': state['snapshot_id']}
    assert '__interrupt__' in graph.invoke(Command(resume=response), config)
    response['overall_reviewed'] = True
    assert graph.invoke(Command(resume=response), config)['handoff']['status'] == 'final'
