"""Strict contracts for synthetic source records and handoff documents."""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Note(StrictModel):
    note_id: str = Field(min_length=1)
    patient_id: str = Field(min_length=1)
    encounter_id: str = Field(min_length=1)
    author: str = Field(min_length=1)
    source: str = Field(min_length=1)
    timestamp: AwareDatetime
    original_text: str = Field(min_length=1)


class CriticalItem(StrictModel):
    item_id: str = Field(min_length=1)
    version: int = Field(ge=1)
    category: str = Field(min_length=1)
    source_references: list[str] = Field(min_length=1)
    observation: str = Field(min_length=1)
    source_reported_severity: str | None = None
    exact_alert_text: str | None = None


class PendingItem(StrictModel):
    item_id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    source: str = Field(min_length=1)
    status: str = Field(min_length=1)
    timing: AwareDatetime | None = None
    owner: str | None = None


class SBARNarrative(StrictModel):
    illness_severity: Literal["Stable", "Watcher", "Unstable"] = "Watcher"
    situation: str = Field(min_length=1)
    background: str = Field(min_length=1)
    assessment: str = Field(min_length=1)
    recommendation: str = Field(min_length=1)


class EscalationRecord(StrictModel):
    item_id: str = Field(min_length=1)
    notified_provider: str = Field(min_length=1)
    notification_method: Literal["Phone", "Page", "In-Person", "EHR Secure Chat", "Previously Aware"]
    notified_at: AwareDatetime
    read_back_confirmed: bool
    notes: str | None = None


class ClarificationEntry(StrictModel):
    author: str = Field(min_length=1)
    role: Literal["outgoing_rn", "incoming_rn", "charge_rn"]
    message: str = Field(min_length=1)
    created_at: AwareDatetime


class HandoffDoc(StrictModel):
    handoff_id: str = Field(min_length=1)
    version: int = Field(ge=1)
    patient_id: str = Field(min_length=1)
    encounter_id: str = Field(min_length=1)
    snapshot_id: str = Field(min_length=1)
    status: Literal["draft", "final"]
    summary: str = Field(min_length=1)
    narrative: str = Field(min_length=1)
    critical_items: list[CriticalItem]
    pending_items: list[PendingItem]
    acknowledgment_status: Literal["pending", "complete"]
    acknowledged_item_ids: list[str]
    model_metadata: dict[str, str | None]
    prompt_metadata: dict[str, str | None]
    mrn: str | None = None
    code_status: str = "Unverified"
    isolation_precautions: str = "Standard"
    sbar: SBARNarrative | None = None
    handoff_lifecycle: Literal[
        "draft", "pending_acceptance", "clarification_requested", "accepted", "superseded"
    ] = "draft"
    outgoing_rn: str | None = None
    incoming_rn: str | None = None
    escalations: list[EscalationRecord] = Field(default_factory=list)


class AuditEntry(StrictModel):
    event_id: str = Field(min_length=1)
    workflow_id: str = Field(min_length=1)
    handoff_id: str = Field(min_length=1)
    version: int = Field(ge=1)
    actor: str = Field(min_length=1)
    action: str = Field(min_length=1)
    timestamp: AwareDatetime
    item_id: str | None = None
    item_version: int | None = Field(default=None, ge=1)
    integrity_metadata: dict[str, str | None] = Field(default_factory=dict)
