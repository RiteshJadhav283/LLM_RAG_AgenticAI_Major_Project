# ShiftCare — AI Clinical Handoff Assistant

**ShiftCare** helps hospital nurses prepare safe, accurate patient handoffs when changing shifts.  
It reads a patient's chart (labs, vitals, medications, pending orders, and progress notes), drafts a clear summary, checks it with strict safety rules, and requires a nurse to review and sign off before the handoff is finalized.

> **Note:** This project uses 15 fictional (synthetic) patient records for demonstration and testing. It is not connected to any live hospital EHR system.

---

## How ShiftCare Works (Architecture)

```mermaid
flowchart LR
    Nurse["Nurse (Streamlit UI / REST API)"] --> Graph["LangGraph Workflow"]
    Graph --> EHR["EHR MCP Server (Patient JSON)"]
    Graph --> Notes["Notes MCP Server (Progress Notes)"]
    EHR --> Extract["Parallel Extractors: Labs, Meds, Vitals"]
    Notes --> Extract
    Extract --> Draft["Draft Generator (Ollama llama3.2:3b or Template Fallback)"]
    Draft --> Guard["Safety Guardrails (Alerts, Citations, Numeric Drift, Injection)"]
    Guard --> Review["Human-in-the-Loop Nurse Review"]
    Review --> DB["SQLite + Hash-Chained Audit Log"]
    Review --> Export["Searchable PDF & FHIR R4 Export"]
```

---

## Nurse Sign-Off Flow

```mermaid
sequenceDiagram
    participant OutRN as Outgoing Nurse
    participant App as ShiftCare + Guardrails
    participant InRN as Incoming Nurse
    participant Audit as Audit Log (SQLite)

    OutRN->>App: Create handoff draft
    App->>App: Run citation, numeric, and alert checks
    App-->>OutRN: Show draft + flagged items
    OutRN->>App: Acknowledge items & sign off
    App->>App: Verify EHR snapshot freshness
    App-->>InRN: Handoff pending co-sign
    InRN->>App: Review & accept handoff
    App->>Audit: Record hash-chained event
```

---

## Why This Project Matters

During shift change, nurses have only a few minutes to pass critical patient details to the next nurse. Missing a critical lab result, allergy, or pending test can lead to serious errors.

ShiftCare solves this by combining:
1. **AI Speed** — Summarizes charts quickly using a local LLM (`llama3.2:3b` via Ollama) or a fast offline template.
2. **Deterministic Safety** — Never trusts the AI blindly. Every draft is checked by rule-based guardrails before a nurse ever signs it.
3. **Human Accountability** — A nurse must review flagged items, confirm everything is accurate, and sign off. Every action is saved in a tamper-evident audit log.

---

## Key Features

- **Parallel Chart Reading (MCP + LangGraph):** Two read-only MCP servers fetch structured patient records and text notes in parallel, then process labs, medications, and vitals at the same time.
- **Safety Guardrails:** Automatically rejects drafts that:
  - Drop a critical lab alert or pending order
  - Change a lab number or unit (numeric drift)
  - Invent fake source IDs (citation integrity)
  - Downplay a critical lab as "normal"
  - Give medication dosing advice
  - Contain prompt-injection text inside notes
- **Automatic Fallback:** If the local Ollama model is offline or fails validation, ShiftCare automatically falls back to a verified template so shift change is never blocked.
- **Nurse Badge Login & Roles:** Includes hospital badge + PIN login (`RN`, `Charge RN`, `Compliance Auditor`) and a clean, acuity-sorted patient list.
- **Two-Way Nurse Sign-Off & Freshness Check:** Supports Outgoing RN sign-off and Incoming RN co-sign, and blocks finalization if new lab results or orders arrived while editing.
- **Searchable PDF & FHIR R4 Export:** Exports clean, text-searchable PDFs and HL7 FHIR R4 `Composition` JSON resources.
- **REST API & Deployment Ready:** Includes a Starlette ASGI API (`/api/v1/*`, `/metrics`, `/health/ready`), `Dockerfile`, `docker-compose.yml`, and a PostgreSQL schema.

---

## Verified Results

- **Automated Tests:** **30 / 30** passing (`python -m pytest -q`)
- **Evaluation Benchmark (`eval/run_eval.py`):** **15 / 15** patient cases passing with **100%** critical-lab recall, **100%** precision, and **100%** verbatim alert preservation.

---

## Tech Stack

| Area | Tools Used |
|---|---|
| **Orchestration** | LangGraph, LangChain |
| **LLM & Schemas** | Ollama (`llama3.2:3b`), PydanticAI, Pydantic v2 |
| **Data Access** | Model Context Protocol (MCP), HL7 FHIR R4 adapter, Hybrid BM25 + Recency RAG |
| **Backend & Storage** | Python, Starlette ASGI API, SQLite (hash-chained audit + checkpoints), PostgreSQL schema |
| **Frontend** | Streamlit (Clinical Workspace), HTML/CSS/JS prototype (`frontend/`) |
| **Testing & Ops** | Pytest, Prometheus metrics, Docker & Docker Compose |

---

## Quick Start

### 1. Run the Nurse Workspace (Streamlit)

```bash
source .venv/bin/activate
python -m streamlit run app.py
```

Open **http://localhost:8501** in your browser.  
You can switch between **Demo template** (works offline with zero setup) and **Local Llama 3.2 3B** (requires [Ollama](https://ollama.com) with `ollama pull llama3.2:3b`).

### 2. Run the REST API (Optional)

```bash
source .venv/bin/activate
uvicorn src.api:app --host 127.0.0.1 --port 8000
```

### 3. Run Tests & Evaluation

```bash
source .venv/bin/activate
python -m pytest -q
python eval/run_eval.py
```

---

## Demo Nurse Accounts (for Badge Login)

| Name | Role | Badge ID | PIN |
|---|---|---|---|
| Priya Deshmukh, RN, BSN | RN | `RN-4412` | `1234` |
| Rahul Nair, RN | RN | `RN-5108` | `1234` |
| Anjali Kulkarni, MSN, Charge RN | Charge RN | `CRN-2091` | `2091` |
| Vikram Joshi, Clinical Auditor | Auditor | `AUD-9001` | `9001` |

---

## Project Structure

```text
├── app.py                  # Main Streamlit nurse workspace
├── mcp_servers/            # Read-only EHR and notes MCP servers
├── src/
│   ├── graph.py            # LangGraph workflow + human-in-the-loop interrupt
│   ├── drafting.py         # PydanticAI + Ollama drafting with template fallback
│   ├── guardrails.py       # Citation, numeric drift, negation, and injection checks
│   ├── service.py          # Transactions, versioning, two-way sign-off, audit log
│   ├── document.py         # SBAR builder, shift delta, unit census, searchable PDF
│   ├── checkpoint.py       # Durable SQLite LangGraph checkpointer
│   ├── rag.py              # Section-aware note chunking + BM25/recency retrieval
│   ├── fhir.py             # HL7 FHIR R4 normalization & Composition export
│   ├── auth.py             # JWT auth, RBAC, and nurse badge login
│   ├── api.py              # Starlette REST API & Prometheus metrics
│   └── schemas.py          # Strict Pydantic v2 data contracts
├── data/                   # 15 synthetic hospital patients, notes, and ground truth
├── eval/                   # Evaluation harness (15-encounter benchmark)
├── tests/                  # 30 unit, integration, adversarial, and UI tests
└── deploy/                 # PostgreSQL schema for production deployment
```
