"""Local review transactions. The durable checkpoint is the validated graph state at review."""
import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from langgraph.types import Command
from src.document import findings, followup_lines, render_document
from src.graph import build_graph
from src.guardrails import validate_guardrails

DEFAULT = Path(__file__).resolve().parents[1] / "runtime" / "shiftcare.db"


@contextmanager
def database(write=False):
    path = Path(os.getenv("SHIFTCARE_DB", DEFAULT))
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY, patient TEXT, payload TEXT);
        CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, body TEXT, digest TEXT);
        CREATE TRIGGER IF NOT EXISTS no_event_change BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'append only'); END;
        CREATE TRIGGER IF NOT EXISTS no_event_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'append only'); END;
        """)
        if write:
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def event(conn, state, action, actor="", item=None):
    row = conn.execute("SELECT digest FROM events ORDER BY seq DESC LIMIT 1").fetchone()
    body = json.dumps(dict(time=datetime.now(timezone.utc).isoformat(), action=action, actor=actor,
                           patient=state["patient_id"], encounter=state["encounter_id"], handoff=state["handoff_id"],
                           version=state["version"], snapshot=state["snapshot_id"], item=item), sort_keys=True)
    digest = hashlib.sha256(((row[0] if row else "") + body).encode()).hexdigest()
    conn.execute("INSERT INTO events(body,digest) VALUES(?,?)", (body,digest))


def audit():
    with database() as conn:
        entries = []
        previous = ""
        for row in conn.execute("SELECT * FROM events ORDER BY seq"):
            previous = hashlib.sha256((previous + row["body"]).encode()).hexdigest()
            if previous != row["digest"]:
                raise ValueError("Audit integrity check failed")
            entries.append(json.loads(row["body"]))
        return entries


def documents(patient):
    with database() as conn:
        return [json.loads(row[0]) for row in conn.execute(
            "SELECT payload FROM documents WHERE patient=? ORDER BY rowid DESC", (patient,))]


def create(patient, encounter, mode):
    config = {"configurable":{"thread_id":str(uuid.uuid4())}}
    graph = build_graph()
    graph.invoke(dict(patient_id=patient, encounter_id=encounter, managed=True, mode=mode), config)
    state = dict(graph.get_state(config).values)
    state["acknowledgments"] = {}
    with database(True) as conn:
        conn.execute("INSERT INTO documents VALUES(?,?,?)", (state["handoff_id"],patient,json.dumps(state)))
        event(conn,state,"created")
    return state


def current(conn, handoff, version):
    row = conn.execute("SELECT payload FROM documents WHERE id=?", (handoff,)).fetchone()
    if not row:
        raise ValueError("Unknown handoff")
    state = json.loads(row[0])
    if state["version"] != version or state.get("handoff"):
        raise ValueError("This draft changed or has been finalized. Reload the current version.")
    return state


def save(conn, state):
    conn.execute("UPDATE documents SET payload=? WHERE id=?", (json.dumps(state),state["handoff_id"]))


def edit(handoff, version, text):
    with database(True) as conn:
        state = current(conn, handoff, version)
        draft = render_document(state, text)
        if not text.strip() or not validate_guardrails(draft, state["snapshot"]["labs"],
                                                     required_followups=followup_lines(state["snapshot"])).passed:
            raise ValueError("Narrative is empty or failed guardrails")
        state.update(narrative=text.strip(), draft=draft, version=version+1, acknowledgments={})
        event(conn,state,"revised")
        save(conn,state)


def required(state):
    return {item["item_id"] for item in state["critical_items"]} | {ref for ref,_ in findings(state["snapshot"])}


def acknowledge(handoff, version, reviewer, items):
    reviewer = reviewer.strip()
    with database(True) as conn:
        state = current(conn,handoff,version)
        if not reviewer or not set(items) <= required(state):
            raise ValueError("Enter a reviewer name and select only current items")
        previous = set(state["acknowledgments"].get(reviewer, []))
        for item in sorted(previous ^ set(items)):
            event(conn,state,"acknowledged" if item in items else "reopened",reviewer,item)
        state["acknowledgments"][reviewer] = sorted(set(items))
        save(conn,state)


def finalize(handoff, version, reviewer, overall):
    reviewer = reviewer.strip()
    with database(True) as conn:
        state = current(conn,handoff,version)
        if not overall or not reviewer or set(state["acknowledgments"].get(reviewer, [])) != required(state):
            raise ValueError("Overall review and all current item acknowledgments are required")
        config = {"configurable":{"thread_id":state["workflow_id"]}}
        graph = build_graph(resume_review=True)
        graph.invoke(state,config)
        response = dict(handoff_id=handoff, version=version, snapshot_id=state["snapshot_id"],
                        acknowledged_item_ids=[i["item_id"] for i in state["critical_items"]],
                        followups=[ref for ref,_ in findings(state["snapshot"])], overall_reviewed=True, reviewer=reviewer)
        result = graph.invoke(Command(resume=response),config)
        if not result.get("handoff"):
            raise ValueError("Review or validation failed")
        state.update(handoff=result["handoff"], reviewer=reviewer)
        save(conn,state)
        event(conn,state,"finalized",reviewer)
