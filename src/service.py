"""Local review transactions. The durable checkpoint is the validated graph state at review."""
import difflib
import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from langgraph.types import Command
from src.document import findings, followup_lines, render_document, safety_banner_fields, sbar_from_snapshot
from src.graph import build_graph
from src.guardrails import validate_guardrails
from src.retrieval import load_snapshot
from src.schemas import ClarificationEntry, EscalationRecord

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
        CREATE TABLE IF NOT EXISTS handoff_versions(
            handoff_id TEXT, version INTEGER, narrative TEXT,
            edited_by TEXT, edit_reason TEXT, created_at TEXT,
            PRIMARY KEY(handoff_id, version)
        );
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
    state["lifecycle"] = "draft"
    state["escalations"] = {}
    state["clarifications"] = []
    state["sbar"] = sbar_from_snapshot(state["snapshot"])
    with database(True) as conn:
        conn.execute("INSERT INTO documents VALUES(?,?,?)", (state["handoff_id"],patient,json.dumps(state)))
        conn.execute(
            "INSERT OR IGNORE INTO handoff_versions VALUES(?,?,?,?,?,?)",
            (state["handoff_id"], state["version"], state["narrative"], "system", "initial_draft",
             datetime.now(timezone.utc).isoformat()),
        )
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


def edit(handoff, version, text, *, edited_by: str = "", edit_reason: str = ""):
    with database(True) as conn:
        state = current(conn, handoff, version)
        draft = render_document(state, text)
        if not text.strip() or not validate_guardrails(
            draft,
            state["snapshot"]["labs"],
            required_followups=followup_lines(state["snapshot"]),
            snapshot=state["snapshot"],
        ).passed:
            raise ValueError("Narrative is empty or failed guardrails")
        new_version = version + 1
        state.update(
            narrative=text.strip(),
            draft=draft,
            version=new_version,
            acknowledgments={},
            lifecycle="draft",
        )
        conn.execute(
            "INSERT OR REPLACE INTO handoff_versions VALUES(?,?,?,?,?,?)",
            (handoff, new_version, state["narrative"], edited_by.strip() or "clinician",
             edit_reason.strip() or "revised", datetime.now(timezone.utc).isoformat()),
        )
        event(conn,state,"revised", edited_by.strip(), edit_reason.strip() or None)
        save(conn,state)


def version_history(handoff: str) -> list[dict]:
    """Return immutable version history rows for a handoff."""
    with database() as conn:
        rows = conn.execute(
            "SELECT version, narrative, edited_by, edit_reason, created_at "
            "FROM handoff_versions WHERE handoff_id=? ORDER BY version ASC",
            (handoff,),
        ).fetchall()
        return [dict(r) for r in rows]


def version_diff(handoff: str, v1: int, v2: int) -> str:
    """Return unified line diff between two saved versions of a handoff."""
    history = {row["version"]: row["narrative"] for row in version_history(handoff)}
    if v1 not in history or v2 not in history:
        raise ValueError("Requested version not found in history")
    return "\n".join(
        difflib.unified_diff(
            history[v1].splitlines(),
            history[v2].splitlines(),
            fromfile=f"v{v1}",
            tofile=f"v{v2}",
            lineterm="",
        )
    )


def record_escalation(
    handoff: str,
    version: int,
    actor: str,
    item_id: str,
    notified_provider: str,
    notification_method: str,
    read_back_confirmed: bool,
    notes: str = "",
) -> dict:
    """Record critical lab provider notification and read-back confirmation."""
    actor = actor.strip()
    if not actor:
        raise ValueError("Clinician name is required to record escalation")
    rec = EscalationRecord(
        item_id=item_id,
        notified_provider=notified_provider.strip(),
        notification_method=notification_method,
        notified_at=datetime.now(timezone.utc),
        read_back_confirmed=read_back_confirmed,
        notes=notes.strip() or None,
    )
    with database(True) as conn:
        state = current(conn, handoff, version)
        valid_ids = {item["item_id"] for item in state["critical_items"]}
        if item_id not in valid_ids:
            raise ValueError(f"Unknown critical item: {item_id}")
        escalations = dict(state.get("escalations", {}))
        escalations[item_id] = rec.model_dump(mode="json")
        state["escalations"] = escalations
        save(conn, state)
        event(conn, state, "escalated", actor, item_id)
    return escalations[item_id]


def signoff_outgoing(
    handoff: str,
    version: int,
    outgoing_rn: str,
    overall: bool,
    *,
    verify_freshness: bool = False,
    require_escalations: bool = False,
) -> dict:
    """Outgoing nurse sign-off transitioning handoff to pending_acceptance."""
    outgoing_rn = outgoing_rn.strip()
    if verify_freshness:
        freshness = check_freshness(handoff)
        if freshness["stale"]:
            detail = ", ".join(freshness["changes"]) or "source snapshot changed"
            raise ValueError(f"Source records changed since draft creation ({detail}). Create a fresh handoff.")
    with database(True) as conn:
        state = current(conn, handoff, version)
        if not overall or not outgoing_rn or set(state["acknowledgments"].get(outgoing_rn, [])) != required(state):
            raise ValueError("Overall review and all current item acknowledgments are required before outgoing sign-off")
        if require_escalations:
            escalations = state.get("escalations", {})
            for item in state["critical_items"]:
                esc = escalations.get(item["item_id"])
                if not esc or (not esc.get("read_back_confirmed") and esc.get("notification_method") != "Previously Aware"):
                    raise ValueError(f"Read-back escalation required for {item['item_id']} before sign-off")
        state["lifecycle"] = "pending_acceptance"
        state["outgoing_rn"] = outgoing_rn
        save(conn, state)
        event(conn, state, "signed_off_outgoing", outgoing_rn)
        return state


def request_clarification(
    handoff: str,
    version: int,
    incoming_rn: str,
    question: str,
    *,
    charge_override: bool = False,
) -> dict:
    """Incoming nurse requests clarification from outgoing nurse."""
    incoming_rn = incoming_rn.strip()
    question = question.strip()
    if not incoming_rn or not question:
        raise ValueError("Incoming clinician name and clarification message are required")
    entry = ClarificationEntry(
        author=incoming_rn,
        role="incoming_rn",
        message=question,
        created_at=datetime.now(timezone.utc),
    )
    with database(True) as conn:
        state = current(conn, handoff, version)
        if state.get("lifecycle") != "pending_acceptance":
            raise ValueError("Clarification can only be requested on a handoff pending acceptance")
        if not charge_override and incoming_rn == state.get("outgoing_rn"):
            raise ValueError("Incoming nurse must differ from outgoing nurse")
        clarifications = list(state.get("clarifications", []))
        clarifications.append(entry.model_dump(mode="json"))
        state["clarifications"] = clarifications
        state["lifecycle"] = "clarification_requested"
        save(conn, state)
        event(conn, state, "clarification_requested", incoming_rn)
        return state


def accept_incoming(
    handoff: str,
    version: int,
    incoming_rn: str,
    *,
    verify_freshness: bool = False,
    charge_override: bool = False,
    override_reason: str = "",
) -> dict:
    """Incoming nurse co-signs and accepts the handoff, producing the final HandoffDoc."""
    incoming_rn = incoming_rn.strip()
    if not incoming_rn:
        raise ValueError("Incoming clinician name is required")
    if verify_freshness:
        freshness = check_freshness(handoff)
        if freshness["stale"]:
            detail = ", ".join(freshness["changes"]) or "source snapshot changed"
            raise ValueError(f"Source records changed since draft creation ({detail}). Create a fresh handoff.")
    with database(True) as conn:
        state = current(conn, handoff, version)
        if state.get("lifecycle") != "pending_acceptance":
            raise ValueError("Outgoing nurse must sign off before incoming acceptance")
        outgoing_rn = state.get("outgoing_rn", "")
        if incoming_rn == outgoing_rn and not (charge_override and override_reason.strip()):
            raise ValueError("Incoming nurse must be different from outgoing nurse unless a Charge RN override reason is provided")
        config = {"configurable": {"thread_id": state["workflow_id"]}}
        graph = build_graph(resume_review=True)
        graph.invoke(state, config)
        response = dict(
            handoff_id=handoff,
            version=version,
            snapshot_id=state["snapshot_id"],
            acknowledged_item_ids=[i["item_id"] for i in state["critical_items"]],
            followups=[ref for ref, _ in findings(state["snapshot"])],
            overall_reviewed=True,
            reviewer=f"{outgoing_rn} -> {incoming_rn}",
        )
        result = graph.invoke(Command(resume=response), config)
        if not result.get("handoff"):
            raise ValueError("Review or validation failed")
        banner = safety_banner_fields(state["snapshot"]["demographics"])
        handoff_doc = dict(result["handoff"])
        handoff_doc.update(
            mrn=banner["mrn"],
            code_status=banner["code_status"],
            isolation_precautions=banner["isolation_precautions"],
            sbar=state.get("sbar"),
            handoff_lifecycle="accepted",
            outgoing_rn=outgoing_rn,
            incoming_rn=incoming_rn,
            escalations=list(state.get("escalations", {}).values()),
        )
        state.update(
            handoff=handoff_doc,
            lifecycle="accepted",
            incoming_rn=incoming_rn,
            reviewer=f"{outgoing_rn} -> {incoming_rn}",
        )
        save(conn, state)
        if charge_override and incoming_rn == outgoing_rn:
            event(conn, state, "charge_override_accept", incoming_rn, override_reason.strip())
        event(conn, state, "accepted_incoming", incoming_rn)
        return state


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


def check_freshness(handoff: str) -> dict:
    """Re-query the source snapshot and detect whether EHR data changed since draft creation."""
    with database() as conn:
        row = conn.execute("SELECT payload FROM documents WHERE id=?", (handoff,)).fetchone()
        if not row:
            raise ValueError("Unknown handoff")
        state = json.loads(row[0])
    latest = load_snapshot.invoke({"patient_id": state["patient_id"], "encounter_id": state["encounter_id"]})
    latest_id = hashlib.sha256(json.dumps(latest, sort_keys=True).encode()).hexdigest()
    changes: list[str] = []
    if latest_id != state["snapshot_id"]:
        old = state["snapshot"]
        if len(latest.get("labs", [])) != len(old.get("labs", [])) or latest.get("labs") != old.get("labs"):
            changes.append("Laboratory results changed")
        if latest.get("medications") != old.get("medications"):
            changes.append("Active medications changed")
        if latest.get("orders") != old.get("orders"):
            changes.append("Pending orders changed")
        if latest.get("vitals") != old.get("vitals"):
            changes.append("Vital signs updated")
        if latest.get("notes") != old.get("notes"):
            changes.append("Progress notes updated")
    return {
        "stale": latest_id != state["snapshot_id"],
        "current_snapshot_id": state["snapshot_id"],
        "latest_snapshot_id": latest_id,
        "changes": changes,
    }


def log_access(patient_id: str, encounter_id: str, handoff_id: str, version: int,
               snapshot_id: str, action: str, actor: str = "") -> None:
    """Record a read or export event in the append-only audit log."""
    state = {
        "patient_id": patient_id,
        "encounter_id": encounter_id,
        "handoff_id": handoff_id,
        "version": version,
        "snapshot_id": snapshot_id,
    }
    with database(True) as conn:
        event(conn, state, action, actor)


def finalize(handoff, version, reviewer, overall, *, verify_freshness: bool = False):
    reviewer = reviewer.strip()
    if verify_freshness:
        freshness = check_freshness(handoff)
        if freshness["stale"]:
            detail = ", ".join(freshness["changes"]) or "source snapshot changed"
            raise ValueError(f"Source records changed since draft creation ({detail}). Create a fresh handoff.")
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
