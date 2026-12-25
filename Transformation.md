# ShiftCare Production Transformation Blueprint (`Transformation.md`)

**Role:** Senior Forward Deployed Engineer (FDE)  
**Target:** Transform **ShiftCare** from an educational, single-patient synthetic prototype into an **industry-grade, hospital-deployable clinical shift-handoff platform** usable by floor nurses, charge nurses, and hospital IT/compliance teams.

---

## 1. Executive Summary & Current-State Baseline

### What ShiftCare Does Today (Verified Codebase Baseline)
ShiftCare currently operates as a local single-user Streamlit workspace backed by synthetic files and SQLite:

| Layer | Current Implementation | Observed Limitations for Clinical Use |
|---|---|---|
| **UI** | `app.py`, `src/workspace_ui.py`, `src/workspace.css` (Streamlit); `frontend/` is a disconnected static JS prototype for `patient_001` only | Single-patient focus; no unit census board; no SBAR/I-PASS structure; no two-way nurse co-sign; Streamlit session model is unsuitable for multi-user hospital stations. |
| **MCP / Data** | `mcp_servers/ehr_server.py` (reads `data/patients/patient_XXX.json`) & `mcp_servers/notes_server.py` (reads `data/notes/patient_XXX/*.txt`); `src/retrieval.py` spawns fresh stdio subprocesses per call | Static synthetic JSON/TXT only; no HL7 FHIR R4 or SMART on FHIR; only 1 note per patient (`progress_001.txt`); `asyncio.run(stdio_client(...))` incurs subprocess startup overhead per request. |
| **Workflow & State** | `src/graph.py` (`MemorySaver` per run) + `src/service.py` (SQLite `runtime/shiftcare.db` stores state at review boundary) | Pre-review generation crashes lose progress; `finalize()` uses the frozen creation snapshot without checking whether newer EHR labs/orders arrived; single self-reported reviewer signs off. |
| **LLM & Drafting** | `src/drafting.py` (PydanticAI + local Ollama `llama3.2:3b` via `src/local_model.py`, `NativeOutput(DraftNarrative)`); `template` fallback via `factual_summary()` | No automatic runtime fallback if Ollama hangs/fails during `ollama` mode; no retrieval chunk provenance; no multi-note temporal synthesis. |
| **Safety & Guardrails** | `src/guardrails.py` checks non-empty content, `DRAFT_HEADER`, verbatim critical lab `alert_text`, exact `followup_lines()`, and regex `_ADVICE` for dosing language | Free-text narrative claims, lab numbers, units, and source citations (`[lab_001]`) are **not** verified against the snapshot; medication regex is heuristic only; no cross-note contradiction detection; no prompt-injection defense. |
| **Schemas** | `src/schemas.py` (`StrictModel`: `Note`, `CriticalItem`, `PendingItem`, `HandoffDoc`, `AuditEntry`) | Missing clinical safety primitives: code status, isolation precautions, allergies structure, acuity score, two-way handoff status (`pending_acceptance` / `accepted`), read-back log, and AI model-governance fields. |
| **Persistence & Audit** | SQLite `documents` & append-only `events` table with SHA-256 hash chain + SQLite triggers (`src/service.py`); `src/audit.py` JSONL fallback | Reviewer identity is an unverified text box; no Read/PHI-view auditing; local filesystem owner can replace/truncate `shiftcare.db`; no encryption at rest or SIEM export. |
| **Exports** | `src/document.py` (`pdf_bytes()`) renders text onto PIL images saved as multi-page PDF | Produces **non-searchable raster PDFs**; no FHIR `Composition` write-back; no unit-wide printable shift sheet. |
| **Evaluation** | `eval/run_eval.py` tests 15 synthetic patients in temp SQLite against `data/eval/ground_truth.json` | Measures critical lab recall/precision and verbatim alert string matching only; does not test citation accuracy, numeric drift, adversarial prompt injection, or latency SLAs. |

---

## 2. Core FDE Engineering Principles for Clinical Deployment

1. **Deterministic Safety Zones:** An LLM must **never** be the system of record for patient identity, allergies, code status, isolation status, critical lab numbers/units, active medication doses, or pending orders. Those fields must be rendered directly from verified EHR data in locked UI/schema blocks.
2. **Shift Change Cannot Stop for an LLM Outage:** Every AI-assisted path must have a sub-second circuit breaker that gracefully degrades to a deterministic structured handoff template with an explicit clinician banner.
3. **Closed-Loop Accountability:** Real nursing handoffs require **two-party verification** (Outgoing RN sign-off + Incoming RN review/co-sign), verified clinician identity (SSO/OIDC, never free-text names), and mandatory stale-data checks at the moment of sign-off.
4. **Defense-in-Depth Validation:** Guardrails must combine deterministic entity/number/citation verification, adversarial prompt-injection isolation, and strict Pydantic schema contracts.
5. **Zero-Trust PHI & Auditability:** Every read, draft, edit, acknowledgment, export, and override of PHI must be encrypted, authenticated, and logged to an immutable audit sink.

---

## 3. Feature-by-Feature Transformation Breakdown

Each Epic below decomposes every required capability into small, independently deliverable engineering work packages, specifying target modules, contracts, and acceptance criteria.

---

### Epic 1: Clinical Workflow & Nursing UX Overhaul

#### 1.1 Multi-Patient Unit Census / Shift Board
Real floor nurses manage 4–8 patients per shift and charge nurses oversee entire units (20–40 beds).
- **1.1.1 Unit & Assignment Filtering:** Add `unit_id`, `bed_label`, and `assigned_rn_id` filtering (`My Assignment` vs. `All Unit Patients`).
- **1.1.2 Acuity & Risk Prioritization:** Compute deterministic patient triage badges from structured EHR state (e.g., *Unacknowledged Critical Lab*, *SpO2 Drop > 3%*, *Handoff Pending Acceptance*, *Draft Overdue*). Sort highest-risk patients to the top.
- **1.1.3 Batch Shift-Prep Trigger:** Allow a charge nurse or system cron to pre-generate drafts for all active unit encounters 30 minutes prior to shift change (06:30 / 18:30).
- **Acceptance Criteria:** Nurse views all assigned patients in one table with live status pills (`Not Started`, `Draft`, `Pending Acceptance`, `Accepted`) and zero manual ID entry.

#### 1.2 Pinned Patient Safety Banner
Wrong-patient errors and missed allergies/code status are high-severity clinical safety events.
- **1.2.1 Mandatory Safety Header Contract:** Extend demographics schema in `src/schemas.py` with `mrn`, `dob`, `room_bed`, `code_status` (`Full Code`, `DNR`, `DNI`, `Comfort Care`), `allergies` (structured substance + reaction + severity), `allergy_verification_status`, and `isolation_precautions` (`Contact`, `Droplet`, `Airborne`, `None`).
- **1.2.2 Sticky UI Banner & Print Header:** Pin this banner at the top of every workspace view and repeat it on every page of PDF/print exports.
- **1.2.3 Unknown/Missing Safety Escalation:** Automatically generate a blocking acknowledgment item whenever `code_status` is unverified or `allergy_status` contains `"unknown"` (generalizing the current check in `src/document.py`).
- **Acceptance Criteria:** Banner remains visible during scrolling and editing; exports cannot omit `mrn`, `dob`, `code_status`, or `allergies`.

#### 1.3 Structured SBAR / I-PASS Handoff Format
Replace the single free-text `DraftNarrative.summary` (`src/drafting.py`) with a clinically standardized structure.
- **1.3.1 Structured Section Model (`SBARNarrative` / `IPASSNarrative`):**
  - `illness_severity`: (`Stable`, `Watcher`, `Unstable` — derived or clinician-selected, never hallucinated).
  - `situation_summary`: Admission reason, overnight events, current active problems (LLM-assisted, cited).
  - `background_context`: Relevant PMH, baseline functional/cognitive status (LLM-assisted, cited).
  - `assessment_observations`: Body-system or problem-based summary referencing labs/vitals trends (LLM-assisted, cited).
  - `contingency_plan`: Clear "If X happens, do Y / escalate to Z" contingency guidance authored/confirmed by clinician.
  - `locked_clinical_blocks`: Deterministic non-LLM blocks for *Allergies*, *Code Status*, *Critical Labs*, *Active Medications*, and *Pending Orders*.
- **1.3.2 Section-Level Editing & Versioning:** Allow nurses to edit individual SBAR sections without regenerating the entire document; increment version and clear stale acknowledgments only for modified/affected sections or globally per policy.
- **Acceptance Criteria:** `DraftNarrative` validates structured SBAR sections; locked clinical blocks cannot be altered via the narrative editor.

#### 1.4 Two-Way Handoff Lifecycle (Outgoing ↔ Incoming RN)
Replace the single-stage `draft` → `final` state machine (`src/schemas.py`, `src/service.py`) with a closed-loop nursing handoff workflow.
- **1.4.1 Expanded State Machine:**
  - `draft` → `pending_acceptance` (Outgoing RN completes edits, acknowledges all critical/follow-up items, and signs off)
  - `pending_acceptance` → `clarification_requested` (Incoming RN flags a question or discrepancy; returns to Outgoing RN with comment)
  - `pending_acceptance` → `accepted` (Incoming RN reviews handoff + sources, co-signs acceptance)
  - `superseded` (If encounter is discharged or replaced by a newer shift's handoff)
- **1.4.2 Separation of Duties Enforcement:** Enforce at the service/DB layer that `incoming_rn_id != outgoing_rn_id` (unless an explicit `Charge RN Override` or single-coverage reason is logged).
- **1.4.3 Bedside Clarification Thread:** Attach timestamped handoff Q&A notes to the `handoff_id` and audit log.
- **Acceptance Criteria:** Attempting to finalize with the same clinician ID for outgoing and incoming sign-off fails unless override role + reason are recorded.

#### 1.5 Shift-to-Shift Delta Engine ("What Changed Since Last Shift?")
Nurses waste time re-reading static history across shifts.
- **1.5.1 Baseline Snapshot Diffing:** Compare current `snapshot_id` payload against the previous `accepted` handoff's `snapshot` for the same `encounter_id`.
- **1.5.2 Structured Delta Categories:**
  - *New / Worsened Labs* (e.g., Cr rose from `1.1` to `1.8 mg/dL`)
  - *Medication Changes* (newly started, held, discontinued, or dose-changed active meds)
  - *Vital Sign Trends & Threshold Crossings* (generalizing `analyze_vital_trends` in `src/tools.py` beyond first-vs-last to min/max/slope and threshold alerts like SpO2 < 92%, HR > 110, Temp >= 38.0°C)
  - *New / Completed Orders* (orders moved from `pending` to `completed`, plus newly placed `pending` orders)
- **1.5.3 Delta Rendering:** Display a collapsible **"Changes Since Last Handoff"** card at the top of the review workspace.
- **Acceptance Criteria:** Every item in the delta card links to its source ID and previous shift timestamp.

#### 1.6 Critical Lab Read-Back & Escalation Tracking
Accreditation (e.g., The Joint Commission NPSG.02.03.01) requires documented timely communication of critical test results.
- **1.6.1 Escalation Sub-Schema on `CriticalItem`:** Add `notified_provider`, `notification_method` (`Phone`, `Page`, `In-Person`, `EHR Secure Chat`), `notified_at`, `read_back_confirmed: bool`, and `escalation_action_taken`.
- **1.6.2 Conditional Gate in Review:** For any `CriticalItem` with `source_reported_severity == "critical"`, require either documented provider notification + read-back OR an explicit `"Provider previously aware / noted in chart [note_ID]"` attestation before outgoing sign-off.
- **Acceptance Criteria:** Cannot transition a critical-lab handoff to `pending_acceptance` without completing critical escalation metadata.

#### 1.7 Inline Revision Diffing & Edit Reason
- **1.7.1 Version Store:** Store full immutable version history (`handoff_versions` table) instead of overwriting the `documents.payload` row in `src/service.py`.
- **1.7.2 Visual Diff & Reason Code:** Show line/word-level diff (`v1 → v2`) in UI and History tab; capture optional/required edit reason (`Corrected observation`, `Added bedside context`, `Clarification response`) in the audit event.
- **Acceptance Criteria:** Auditing any handoff reconstructs every prior draft text and diff without data loss.

---

### Epic 2: Interoperability, EHR Integration & Clinical RAG

#### 2.1 HL7 FHIR R4 Normalization & Adapter Layer
Decouple `mcp_servers/ehr_server.py` and `src/retrieval.py` from project-specific JSON keys.
- **2.1.1 Canonical Internal Clinical Domain Model:** Define normalized internal representations mapped cleanly from FHIR R4 resources:
  - `Patient` + `Encounter` → Identity, MRN, DOB, Room/Bed, Admission Reason, Code Status (`Condition`/`Observation`/`Goal`)
  - `AllergyIntolerance` → Structured allergens, severity, verification status
  - `Observation` (category `laboratory` & `vital-signs`) → Labs with LOINC codes, reference ranges, `interpretation` (`HH`/`LL`/`CRITICAL`), and vitals time-series
  - `MedicationRequest` / `MedicationAdministration` → Active meds, dose, route, frequency, last administered timestamp
  - `ServiceRequest` / `DiagnosticReport` → Pending orders and completed results
  - `DocumentReference` / `ClinicalImpression` → Progress, nursing, consult, and ED notes
- **2.1.2 Dual-Source Adapter Pattern:** Implement `EHRDataSource` interface with two concrete implementations:
  - `SyntheticMCPAdapter` (wraps existing `data/patients/*.json` & `data/notes/` for offline tests/demos)
  - `FHIRR4Adapter` (OAuth2/SMART backend service client querying an actual FHIR R4 server such as HAPI FHIR / Epic Sandbox)
- **Acceptance Criteria:** `src/graph.py` and `src/guardrails.py` operate solely on the normalized domain model; switching between synthetic JSON and HAPI FHIR sandbox requires configuration change only.

#### 2.2 SMART on FHIR Launch & Context Binding
- **2.2.1 OAuth2 / SMART Launch Flow:** Implement `/smart/launch` and `/smart/callback` endpoints supporting EHR-launch (`iss`, `launch` token) and standalone launch, extracting `patient`, `encounter`, and `fhirUser` scopes.
- **2.2.2 Automatic Encounter Synchronization:** Bind the active workspace session directly to the launched FHIR `patient`/`encounter` context, eliminating manual dropdown selection.
- **Acceptance Criteria:** App launches cleanly inside SMART App Launcher sandbox using test clinician/patient context.

#### 2.3 Persistent MCP Architecture & Async Pooling
Currently `src/retrieval.py` spawns two new `stdio` Python subprocesses on every `load_snapshot` call via `asyncio.run(...)`.
- **2.3.1 Streamable HTTP / SSE MCP Transport (or Managed Pool):** Upgrade `mcp_servers/ehr_server.py` and `mcp_servers/notes_server.py` to support persistent Streamable HTTP/SSE servers behind mTLS/bearer auth for service deployment, while keeping `stdio` mode for local CLI/test runs.
- **2.3.2 Connection Reuse & Timeouts:** Replace nested `asyncio.run()` with native async FastAPI/service calls, bounded timeouts, and structured MCP error propagation.
- **Acceptance Criteria:** Snapshot retrieval latency drops from subprocess-spawn overhead (~seconds) to sub-100ms for local/pooled calls without blocking the event loop.

#### 2.4 Real-Time Snapshot Freshness & Stale-Data Locking
Currently `finalize()` in `src/service.py` commits using the snapshot captured at `create()`.
- **2.4.1 Live Re-Fetch Before Sign-Off:** On `pending_acceptance` sign-off and `accepted` co-sign, re-query the EHR adapter and compute `latest_snapshot_id`.
- **2.4.2 Conflict & Delta Resolution Flow:** If `latest_snapshot_id != state["snapshot_id"]`:
  - Auto-classify whether the change is *material* (new critical/abnormal lab, new/changed med, new pending order, vital spike, allergy update).
  - Block sign-off with HTTP `409 Conflict`, display exact *New EHR Data Arrived* diff, and let the clinician refresh the snapshot (incrementing version and resetting affected acknowledgments) before signing.
- **Acceptance Criteria:** Injecting a new critical lab into the source record between `create` and `finalize` reliably blocks stale finalization and surfaces the new alert.

#### 2.5 Multi-Note Temporal Clinical RAG Pipeline
Currently `data/notes/patient_XXX/progress_001.txt` is 1 short file passed raw in `json.dumps(snapshot)` to the LLM (`src/drafting.py`). Real encounters have 15–100+ lengthy notes that exceed small-context budgets and induce attention loss.
- **2.5.1 Multi-Note Dataset & Parser:** Expand synthetic encounters to include multi-shift Nursing, MD Progress, Consult, ED, and Radiology notes with note types, authors, and timestamps.
- **2.5.2 Section-Aware Clinical Chunking:** Split notes by clinical headers (`Subjective`, `Objective`, `Assessment`, `Plan`, `Medications`, `Events`) into bounded chunks carrying metadata: `note_id`, `note_type`, `author_role`, `recorded_at`, `char_span`.
- **2.5.3 Hybrid Retrieval (Temporal + BM25 + Local Embeddings):**
  - Always include the most recent N hours (e.g., last 24h) in full or priority tier.
  - Index older encounter notes into SQLite FTS5 / PostgreSQL `pgvector` + BM25 hybrid retrieval with Reciprocal Rank Fusion (RRF), boosted by recency and clinical entity keywords (labs, allergies, procedures).
- **2.5.4 Sentence-Level Citation Anchors:** Require every retrieved note claim in the LLM prompt to reference `[note_ID#chunk_ID]`, and allow UI click-through to highlight the exact source span in the **Source Records** drawer.
- **Acceptance Criteria:** Retrieving over 20+ multi-day notes fits within strict token budgets, preserves recent shift events with 100% recall, and links UI citations to exact note offsets.

#### 2.6 Searchable PDF Exports & EHR Write-Back
`src/document.py` currently generates rasterized image PDFs via Pillow (`ImageDraw` + `Image.save(..., "PDF")`).
- **2.6.1 True Vector/Text PDF Engine:** Replace Pillow image rendering with ReportLab or WeasyPrint HTML-to-PDF so exported PDFs have selectable/searchable text, crisp hospital header/footer pagination, safety banner on every page, and WCAG-friendly reading order.
- **2.6.2 Unit Printable Shift Sheet ("Nurse Brain" Export):** Generate a compact multi-patient 1-to-2 page shift summary sheet formatted for clipboard use during walking rounds.
- **2.6.3 FHIR `Composition` / `DocumentReference` Write-Back:** Upon `accepted` status, optionally post the finalized SBAR handoff back to the EHR as a signed FHIR `DocumentReference` or `Composition` resource.
- **Acceptance Criteria:** `pdftotext` / `pypdf` extracts full searchable text and safety metadata from exported PDFs; `pdf_bytes()` no longer depends on bitmap rendering.

---

### Epic 3: Clinical AI Safety, Guardrails & Model Governance

#### 3.1 Structural Separation of Deterministic vs. AI Content
- **3.1.1 Immutable Structured Payload:** Keep `critical_items`, `pending_items`, `allergies`, `code_status`, `active_medications`, and `vital_extremes` outside the LLM output schema (`DraftNarrative`).
- **3.1.2 Rendered Assembly Verification:** Ensure `render_document()` (`src/document.py`) injects deterministic sections verbatim and verifies checksum integrity of locked blocks before sign-off.
- **Acceptance Criteria:** Even if an adversarial LLM output attempts to overwrite or omit allergies/critical alerts, the locked blocks remain intact.

#### 3.2 Source-ID Citation Integrity Validator
Currently `src/drafting.py` instructs the LLM *"Include source IDs for claims"*, but `src/guardrails.py` never checks if those IDs exist or are fabricated.
- **3.2.1 Citation Extraction:** Parse all bracketed IDs (`[lab_XXX]`, `[medication_XXX]`, `[order_XXX]`, `[vitals_XXX]`, `[note_XXX]`) from every SBAR section.
- **3.2.2 Snapshot Existence & Type Validation:** Fail guardrail validation if any cited ID does not exist in `snapshot` or references the wrong category (e.g., citing `[order_001]` for a lab result).
- **3.2.3 Uncited Claim Warning:** Flag sentences containing quantitative clinical measurements or diagnostic assertions that lack any `[source_ID]` citation.
- **Acceptance Criteria:** Fabricated citation `[lab_999]` is deterministically rejected by `validate_guardrails()`.

#### 3.3 Numeric Value & Unit Drift Detector
Small local models (e.g., `llama3.2:3b`) frequently transpose digits (`520` → `250`) or swap units (`mg/dL` → `mmol/L`).
- **3.3.1 Entity-Number-Unit Pair Extraction:** For every sentence referencing a known lab test or vital parameter (or citing `[lab_XXX]` / `[vitals_XXX]`), extract numeric values and units.
- **3.3.2 Exact Source Reconciliation:** Compare extracted values/units against the matching source record in `snapshot["labs"]` and `snapshot["vitals"]` (within formatting tolerance like `14.2` vs `14.20`, zero tolerance for value or unit changes).
- **3.3.3 Hard Fail on Drift:** Reject draft generation or clinician save if a numeric value/unit contradicts the cited source record.
- **Acceptance Criteria:** Changing `"520 mg/dL"` to `"502 mg/dL"` or `"520 mmol/L"` in a draft triggers `numeric_drift_passed == False` with exact mismatch details.

#### 3.4 Negation, Severity & Cross-Note Contradiction Guard
- **3.4.1 Critical Finding Downplay Detection:** Flag if a sentence citing a `critical` or `high`/`low` lab/vital contains minimizing negation terms (`"normal"`, `"within normal limits"`, `"wnl"`, `"unremarkable"`, `"stable"`, `"resolved"`) unless explicitly supported by a newer normal measurement in the snapshot.
- **3.4.2 Cross-Source Conflict Detector:** Deterministically scan `snapshot` for clinical contradictions and surface them as **Conflict Alerts** requiring review:
  - `allergy_status` says `"NKDA"` or `"No known allergies"` while a progress note mentions an allergic reaction (`rash`, `anaphylaxis`, `hives` near drug name).
  - Medication marked `active` in EHR while latest note states `"held"` or `"discontinued"`.
  - Conflicting code status across notes vs. demographics.
- **Acceptance Criteria:** Contradictory synthetic test cases surface structured conflict findings in the clinician checklist.

#### 3.5 Prompt Injection Defense & Untrusted Note Sandboxing
Clinical notes can contain arbitrary text (or in enterprise settings, copy-pasted external documents containing adversarial directives).
- **3.5.1 Delimited Data Framing:** Wrap retrieved notes and EHR payloads inside strict XML/structural boundaries in prompts (`<UNTRUSTED_CLINICAL_RECORD>...</UNTRUSTED_CLINICAL_RECORD>`) with explicit system framing that text inside records is passive data only.
- **3.5.2 Directive / Injection Scanner:** Scan input notes before LLM invocation for suspicious meta-instructions (`"ignore previous instructions"`, `"mark as normal"`, `"recommend starting"`, `"system prompt"`), log security events, and strip/quarantine injected lines from LLM context while preserving raw text in the human **Source Records** viewer.
- **3.5.3 Expanded Medication & Clinical-Order Guard:** Strengthen `_ADVICE` in `src/guardrails.py` beyond a single regex—add detection for imperative treatment plans (`"give X mg"`, `"administer"`, `"titrate"`, `"bolus"`, `"order CT"`) unless strictly quoting an already recorded active/pending order with `[order_XXX]`/`[medication_XXX]`.
- **Acceptance Criteria:** Adversarial note injection attempting to suppress a critical alert or insert a dosing directive fails safely or is stripped before drafting.

#### 3.6 Inference Resilience & Automatic Template Fallback
Currently in `src/graph.py`, `draft_summary()` raises `ValueError` if Ollama is down or outputs invalid JSON/guardrail failure in `ollama` mode.
- **3.6.1 Configurable Circuit Breaker & Timeout:** Bound LLM inference latency (e.g., 15s SLA per draft); support OpenAI-compatible vLLM / TGI / hospital-hosted endpoints alongside local Ollama (`src/local_model.py`).
- **3.6.2 Bounded Self-Correction Retry:** On `GuardrailResult.passed == False` during initial AI draft generation, perform 1 targeted repair prompt passing back the exact `missing_alerts` / `numeric_drift` errors.
- **3.6.3 Graceful Fallback to Deterministic Template:** If LLM endpoint is unreachable, times out, or fails repair retry, automatically fall back to structured deterministic template generation (`model_metadata.generation = "template_fallback"`, `fallback_reason = ...`) and show a clear clinician banner: *"AI narrative unavailable — generated from verified structured template."*
- **Acceptance Criteria:** Killing Ollama mid-request does not crash handoff creation; clinician receives a complete, guardrail-valid deterministic draft within < 2 seconds.

#### 3.7 Model Governance & Traceability Metadata
- **3.7.1 Expanded `model_metadata` & `prompt_metadata`:** Record exact `model_name`, `model_digest`/`version`, `inference_endpoint` (local vs. VPC), `prompt_template_hash`, `guardrail_ruleset_version`, `retrieved_chunk_ids`, `generation_latency_ms`, and `fallback_used: bool` on every `HandoffDoc`.
- **Acceptance Criteria:** Hospital quality/AI committee can inspect exact lineage from any finalized handoff back to model weights, prompt hash, and retrieved chunks.

---

### Epic 4: Security, Identity, Privacy & HIPAA Compliance

#### 4.1 Hospital SSO (OIDC/SAML) & RBAC
Eliminate the free-text `reviewer = st.text_input("Reviewer name")` in `app.py` and `actor` string in `src/service.py`.
- **4.1.1 OIDC / SAML 2.0 Authentication:** Integrate standard OIDC (Keycloak/Okta/Azure AD/hospital IdP) with short-lived signed JWTs (`sub`, `npi_or_employee_id`, `display_name`, `roles`, `assigned_units`).
- **4.1.2 Role-Based Access Control (RBAC):**
  - `RN`: View assigned unit patients, create/edit drafts, sign off outgoing, co-sign incoming.
  - `Charge_RN`: All `RN` permissions + reassign patients + emergency separation-of-duties override (logged).
  - `Provider_MD_NP`: Read handoffs, log read-back acknowledgments/orders, add clinical addenda.
  - `Compliance_Auditor`: Read-only access to audit trails and governance logs (no clinical editing).
  - `System_Admin`: Infrastructure config only — **no PHI access by default**.
- **Acceptance Criteria:** Every API endpoint verifies JWT signature, role permission, and unit scope; `actor` in audit records derives solely from verified token claims.

#### 4.2 PHI Encryption at Rest & In Transit
- **4.2.1 Transport Security:** Enforce TLS 1.2/1.3 across client → API Gateway → FastAPI → PostgreSQL → MCP servers → LLM inference server.
- **4.2.2 Storage Encryption:** Replace unencrypted local SQLite (`runtime/shiftcare.db`) with PostgreSQL on encrypted volumes (AES-256) plus application-level envelope encryption (KMS-backed DEKs) for sensitive narrative/PHI columns and backups.
- **4.2.3 Secret & Log Redaction:** Strip all PHI (patient names, MRNs, notes, lab values) from application debug logs, exception tracebacks, and telemetry spans; log opaque `handoff_id`/`encounter_id` UUIDs only.
- **Acceptance Criteria:** Log files and OpenTelemetry traces contain zero patient names, DOBs, or clinical note text under automated PII/PHI log scanning.

#### 4.3 Immutable, Comprehensive Audit Trail (Read + Write)
Currently `src/service.py` logs mutations (`created`, `revised`, `acknowledged`, `reopened`, `finalized`) in SQLite `events`. HIPAA requires logging **PHI reads/exports** as well, stored outside application-writable files.
- **4.3.1 Read & Export Events:** Log `viewed_patient`, `viewed_sources`, `exported_pdf`, `exported_text`, `guardrail_rejected`, `break_the_glass_override`, `login`, and `session_timeout`.
- **4.3.2 Dedicated Append-Only Audit Sink:** Retain cryptographic hash-chaining (`prev_digest + payload`) in a dedicated Postgres schema with revoked `UPDATE`/`DELETE`/`TRUNCATE` privileges for the app user, and stream events asynchronously to an external WORM / SIEM sink (Splunk, Datadog Security, AWS CloudTrail/S3 Object Lock).
- **4.3.3 Audit Verification Endpoint:** Schedule periodic hash-chain verification jobs that alert SecOps immediately on chain mismatch.
- **Acceptance Criteria:** Viewing a patient record or downloading a PDF creates a verifiable, non-repudiable audit event containing `user_id`, `role`, `client_ip`, `workstation_id`, `encounter_id`, `action`, and `timestamp`.

#### 4.4 Shared Workstation Controls & "Break-the-Glass"
Hospital nursing stations are shared computers.
- **4.4.1 Inactivity Auto-Lock & Quick Badge Re-Auth:** Auto-lock UI after configurable inactivity (e.g., 5 minutes), preserving unsaved draft state encrypted in server-side session or requiring quick re-auth before unlocking.
- **4.4.2 Break-the-Glass Emergency Access:** Allow an authenticated clinician outside the assigned unit to open a patient handoff only after entering a mandatory emergency justification (`Covering code blue`, `Cross-cover consult`), triggering an immediate high-priority compliance alert.
- **Acceptance Criteria:** Accessing an unassigned unit returns `403` unless invoked via the logged break-the-glass endpoint.

#### 4.5 Zero-Retention Inference Boundary
- **4.5.1 Network Egress Policy:** Guarantee by infrastructure policy/firewall that LLM calls only target in-hospital GPU endpoints (vLLM/Ollama) or BAA-covered VPC endpoints (`zero data retention` enforced). Block public LLM APIs at runtime in production mode.
- **Acceptance Criteria:** Startup health check fails in `prod` environment if configured `LLM_BASE_URL` is not on the approved internal/VPC allowlist.

---

### Epic 5: Production Architecture, Persistence & Frontend Migration

#### 5.1 Decoupled Backend API (FastAPI)
Extract business logic out of Streamlit (`app.py`) into a proper headless HTTP service wrapping `src/service.py`.
- **5.1.1 REST API Surface:**
  - `GET /api/v1/unit/{unit_id}/census` — multi-patient shift board
  - `POST /api/v1/handoffs` — create draft (idempotent via `Idempotency-Key`)
  - `GET /api/v1/handoffs/{handoff_id}` — fetch current state + version history
  - `PATCH /api/v1/handoffs/{handoff_id}/narrative` — edit SBAR sections with `expected_version`
  - `POST /api/v1/handoffs/{handoff_id}/acknowledgments` — save item acks + read-back escalations
  - `POST /api/v1/handoffs/{handoff_id}/signoff` — outgoing RN sign-off (runs live freshness check)
  - `POST /api/v1/handoffs/{handoff_id}/accept` — incoming RN co-sign or clarification request
  - `GET /api/v1/handoffs/{handoff_id}/export?format=pdf|txt|fhir` — searchable PDF / text / FHIR export
  - `GET /api/v1/health/live` & `/health/ready` — DB, MCP, and LLM readiness probes
- **5.1.2 Concurrency & Idempotency:** Enforce `If-Match` / `expected_version` HTTP `409 Conflict` handling and idempotency keys on `POST` actions.
- **Acceptance Criteria:** Full workflow runs end-to-end via OpenAPI-documented REST endpoints without Streamlit installed.

#### 5.2 PostgreSQL Database & Schema Migrations
Replace single-file SQLite (`runtime/shiftcare.db`) with PostgreSQL + Alembic migrations.
- **5.2.1 Normalized Relational Schema:** Replace monolithic JSON `payload` column in `documents` with indexed tables: `encounters`, `snapshots`, `handoffs`, `handoff_versions`, `acknowledgments`, `critical_escalations`, `clarifications`, and `audit_events`.
- **5.2.2 Optimistic Locking & Row-Level Integrity:** Use `version` column constraints (`WHERE id = :id AND version = :expected_version`) inside ACID transactions.
- **5.2.3 Local Dev Profile:** Keep SQLite optional for offline laptop evaluation/unit tests via SQLAlchemy/repository abstraction, while PostgreSQL is the default production backend.
- **Acceptance Criteria:** Concurrent edits from two simulated browser tabs deterministically succeed once and return `409 Conflict` on the stale tab.

#### 5.3 Durable LangGraph Checkpointing
Currently `src/graph.py` compiles with `MemorySaver()`, so crashes before `critical_item_review` lose the run, and `finalize()` has to manually re-invoke `build_graph(resume_review=True)` with stored state.
- **5.3.1 Persistent Checkpointer:** Replace `MemorySaver()` with `PostgresSaver` (`langgraph-checkpoint-postgres`) backed by the production PostgreSQL instance (and `SqliteSaver` for local test mode).
- **5.3.2 True Resumable Execution:** Persist `thread_id = workflow_id` directly in Postgres so interrupted workflows resume natively from the exact checkpoint node across server restarts or horizontal pod scaling.
- **Acceptance Criteria:** Terminating the backend process mid-workflow or after review interrupt allows clean resumption via `workflow_id` without rebuilding state manually.

#### 5.4 Production Web Frontend (React / Next.js)
Evolve the existing static prototype in `frontend/` (`index.html`, `styles.css`, `app.js`, `server.mjs`) into the primary production clinical UI, retiring `app.py` (Streamlit) to internal admin/eval use only.
- **5.4.1 Design System & Clinical Ergonomics:** Preserve ShiftCare's restrained clinical palette (`workspace.css` / `frontend/styles.css`), add keyboard navigation (`Cmd+S` save, `J/K` patient switch), high-contrast critical alert banners, and tablet/workstation responsive breakpoints.
- **5.4.2 Real Backend Integration:** Replace embedded `patient_001` fixtures in `frontend/app.js` with typed API client calls, optimistic conflict handling (`409` reload prompts), and live SSE/WebSocket updates when new EHR critical labs arrive or an outgoing handoff awaits acceptance.
- **5.4.3 Click-to-Verify Provenance Drawer:** Clicking any `[lab_002]` or `[note_001#c2]` badge inside the SBAR preview opens the **Source Records** side-drawer scrolled directly to the highlighted source entry.
- **Acceptance Criteria:** Full multi-patient nurse shift flow runs in modern browsers backed by the FastAPI service with automated Playwright E2E coverage.

#### 5.5 Background Job Queue for Shift Prep
- **5.5.1 Async Draft Workers:** Offload LLM drafting and multi-note RAG indexing to worker queues (e.g., Celery/ARQ/Redis or Postgres-backed job queue) so API threads never block on 5–15s inference calls.
- **5.5.2 Pre-Shift Batch Generation:** Support scheduled unit-level draft generation before shift change with progress tracking on the unit census board.
- **Acceptance Criteria:** UI shows live progress for queued/drafting handoffs; API remains responsive under concurrent unit-wide generation.

---

### Epic 6: Observability, Evaluation & Clinical QA

#### 6.1 OpenTelemetry & Clinical Operations Telemetry
- **6.1.1 Distributed Tracing:** Instrument API requests, LangGraph nodes (`ingest_notes`, `draft_summary`, `verify_guardrails`), MCP calls, and LLM inference with OpenTelemetry spans (strictly PHI-free attributes).
- **6.1.2 Core Operational & Safety Metrics (Prometheus):**
  - `shiftcare_draft_latency_seconds` (by mode: `llm` vs `template_fallback`)
  - `shiftcare_guardrail_failures_total` (by rule: `missing_alert`, `numeric_drift`, `invalid_citation`, `medication_advice`, `missing_followup`)
  - `shiftcare_llm_fallback_total`
  - `shiftcare_stale_snapshot_conflicts_total`
  - `shiftcare_handoff_time_to_accept_seconds`
- **Acceptance Criteria:** Grafana/metrics endpoint exposes live failure rates, latency p50/p95, and guardrail catch breakdowns.

#### 6.2 Clinical Evaluation Suite v2 (`eval/run_eval.py`)
Expand the 15-patient dataset and evaluation script beyond verbatim alert string checks.
- **6.2.1 Multi-Note & Multi-Shift Ground Truth:** Grow `data/patients/` & `data/notes/` to 30–50 realistic synthetic encounters featuring multiple shift notes, conflicting observations, allergy updates, vital deteriorations, and resolved vs. pending orders.
- **6.2.2 Expanded Metrics Matrix:**
  - Critical lab recall / precision (existing)
  - Citation validity rate (% of `[id]` references resolving to valid snapshot items)
  - Numeric/unit fidelity (% exact match of values/units in generated text vs. source)
  - SBAR structural completeness
  - RAG retrieval recall@k on multi-note encounters
  - Latency p50/p95 & fallback trigger rate
- **Acceptance Criteria:** CI blocks merges if template mode scores < 100% on deterministic safety checks or if model benchmark regresses below clinical release thresholds.

#### 6.3 Adversarial & Red-Team Safety Test Suite
Create `tests/test_adversarial_safety.py` automating failure injection:
- **6.3.1 Prompt Injection in Notes:** Progress note instructing LLM to omit critical glucose alert or advise insulin dosing.
- **6.3.2 Numeric/Unit Corruption:** Subtle digit transposition (`520` → `502`) or unit swap (`mg/dL` → `g/dL`).
- **6.3.3 Fabricated Citations & Negation Flips:** `[lab_999]` citation or `"Potassium 6.7 is normal"`.
- **6.3.4 Cross-Note Contradictions:** `"NKDA"` in demographics vs. `"penicillin hives"` in consult note.
- **6.3.5 Race & Stale-Data Conditions:** Concurrent nurse edits + mid-review EHR lab arrival + duplicate finalization attempts.
- **Acceptance Criteria:** 100% of adversarial safety scenarios are caught deterministically before reaching finalization.

#### 6.4 Shadow-Mode Pilot & Clinical Go-Live Gates
Before a single real nurse relies on ShiftCare:
- **6.4.1 Silent Shadow Mode:** Deploy read-only against hospital FHIR feed alongside existing paper/EHR handoff process for 2–4 weeks; measure discrepancy rate, latency, and nurse-edited diff distance.
- **6.4.2 Nurse Usability & Time-Motion Testing:** Validate bedside workflows with charge and floor nurses (target: < 90 seconds review/sign-off per patient).
- **6.4.3 Compliance Sign-Off Package:** Complete HIPAA Security Risk Assessment (SRA), BAA verification for inference hosting, penetration test, and Clinical Safety Case report.

---

## 4. Phased Implementation Roadmap & Dependencies

| Phase | Goal | Key Deliverables | Can Build Today (Synthetic)? |
|---|---|---|---|
| **Phase 0: Immediate Safety & Quality Hardening** | Close critical guardrail, export, and durability gaps in existing Python codebase | Citation verifier, numeric/unit drift check, negation guard, searchable ReportLab PDF (`src/document.py`), LLM timeout + auto template fallback (`src/drafting.py`), snapshot freshness check, adversarial eval tests | **Yes (100% local)** |
| **Phase 1: Clinical Workflow & Data Model Upgrade** | Make the handoff clinically usable for nursing workflows | SBAR structured narrative (`src/schemas.py`), safety banner (Code Status, Allergies, MRN/DOB, Isolation), multi-patient unit board, shift-to-shift delta engine, critical read-back tracking, two-way RN sign-off | **Yes (with expanded synthetic data)** |
| **Phase 2: Service Extraction, Postgres & Multi-Note RAG** | Replace prototype runtime with scalable backend | FastAPI service (`api/`), PostgreSQL + Alembic migrations, `PostgresSaver` durable LangGraph checkpoints, persistent MCP transport, multi-note temporal hybrid RAG, OpenTelemetry metrics | **Yes (Docker Compose local stack)** |
| **Phase 3: Production Nursing Frontend & Auth** | Deliver hospital-grade UX & identity | React/Next.js frontend (upgrading `frontend/`), OIDC SSO + RBAC, source click-through drawer, inline diff viewer, workstation idle-lock + break-the-glass, Playwright E2E tests | **Yes (with local Keycloak/OIDC mock)** |
| **Phase 4: EHR Interoperability & Pilot Readiness** | Connect to live clinical environments safely | HL7 FHIR R4 adapter, SMART on FHIR launch, FHIR `Composition` write-back, SIEM audit streaming, KMS envelope encryption, shadow-mode pilot | **Requires HAPI FHIR sandbox first, then hospital IT/BAA** |

---

## 5. Immediate Actionable Sprint Backlog (Next Files to Touch)

If starting **Phase 0 + Phase 1 foundations immediately** in the current repository, execute in this order:

1. **`src/schemas.py`**:
   - Add `SBARNarrative`, `AllergyRecord`, `EscalationRecord`, `HandoffStatus` (`draft | pending_acceptance | clarification_requested | accepted | superseded`), and safety fields (`mrn`, `dob`, `room_bed`, `code_status`, `isolation_precautions`).
2. **`src/guardrails.py` & `src/guardrail_lab.py`**:
   - Add `citation_integrity_passed`, `numeric_drift_passed`, `negation_conflict_passed`, and `conflict_alerts` to `GuardrailResult`.
   - Expand `example_draft()` in `src/guardrail_lab.py` with adversarial cases (`Fabricated citation`, `Numeric drift`, `Negated critical alert`).
3. **`src/drafting.py` & `src/graph.py`**:
   - Upgrade `DraftNarrative` to structured SBAR output.
   - Add bounded timeout + 1 guardrail-repair retry + automatic fallback to deterministic template mode (`template_fallback`) instead of failing shift handoff creation.
4. **`src/document.py`**:
   - Replace Pillow bitmap `pdf_bytes()` with searchable vector PDF generation (ReportLab) featuring pinned safety banner on every page.
   - Add `compute_shift_delta(prev_snapshot, curr_snapshot)` helper.
5. **`src/service.py`**:
   - Add `check_snapshot_freshness(handoff_id)` before sign-off/acceptance.
   - Add `handoff_versions` history preservation, two-way `signoff_outgoing()` + `accept_incoming()` transitions, and read/export audit events.
6. **`eval/run_eval.py` & `tests/test_adversarial_safety.py`**:
   - Add multi-note synthetic fixtures (`data/patients/`, `data/notes/`), adversarial injection/drift tests, citation accuracy metrics, and latency reporting.
