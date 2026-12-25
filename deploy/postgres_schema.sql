-- ShiftCare Production PostgreSQL Schema (Phase 2/4 Target)

CREATE TABLE IF NOT EXISTS handoffs (
    handoff_id UUID PRIMARY KEY,
    patient_id TEXT NOT NULL,
    encounter_id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    lifecycle TEXT NOT NULL DEFAULT 'draft',
    outgoing_rn TEXT,
    incoming_rn TEXT,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_handoffs_patient ON handoffs (patient_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS handoff_versions (
    handoff_id UUID NOT NULL REFERENCES handoffs(handoff_id) ON DELETE RESTRICT,
    version INTEGER NOT NULL,
    narrative TEXT NOT NULL,
    edited_by TEXT NOT NULL,
    edit_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (handoff_id, version)
);

CREATE TABLE IF NOT EXISTS audit_events (
    seq BIGSERIAL PRIMARY KEY,
    body JSONB NOT NULL,
    digest TEXT NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE OR REPLACE FUNCTION prevent_audit_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'audit_events is append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS no_audit_update ON audit_events;
CREATE TRIGGER no_audit_update BEFORE UPDATE ON audit_events
FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation();

DROP TRIGGER IF EXISTS no_audit_delete ON audit_events;
CREATE TRIGGER no_audit_delete BEFORE DELETE ON audit_events
FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation();
