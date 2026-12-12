# ShiftCare | Clinical handoff workspace

ShiftCare prepares a shift-change handoff from a fictional patient's notes, labs, medications, vital signs, and pending orders. A reviewer can inspect the original sources, edit the narrative, acknowledge flagged items, and export a reviewed document. This college project uses synthetic educational records and has no connection to Epic or live patient systems.

## Run on this Mac

Run these commands from the project directory. The existing virtual environment already contains the tested dependencies.

```bash
source .venv/bin/activate
python -m streamlit run app.py
```

Open http://localhost:8501. Choose **Demo template** to exercise the complete review workflow without a model download. For a fresh installation, create a virtual environment with Python (tested with 3.15.2), activate it, and run `python -m pip install -r requirements.txt` first. Ollama is installed separately.

## Local Llama 3.2 3B

The first local-generation request attempts to start Ollama automatically. If startup fails, open the Ollama desktop application, or run `ollama serve` in a separate terminal. Download the model once with `ollama pull llama3.2:3b`. The [Ollama model listing](https://ollama.com/library/llama3.2:3b) gives a model size of approximately 2 GB. In Streamlit choose **Local Llama 3.2 3B**, then **Create handoff**. The LangGraph drafting step calls a PydanticAI agent with Ollama at localhost port 11434 and validates its structured narrative. An unavailable model or invalid response fails generation. The template is a separately selected mode.

## Try the review flow

1. Select **Demo Patient 002**. Generate a draft and open **Source records**. The glucose alert in the checklist should match the source text exactly.
2. Edit and save the narrative. Saving creates a new document version and clears acknowledgments from the earlier version. Source alerts, pending orders, selected vital changes, and unknown allergy status are rendered separately from the editable narrative.
3. Enter a demo reviewer name. Check the findings you reviewed and save those acknowledgments. Partial progress persists across restarts for that name and version.
4. Confirm overall review and finalize. The service rejects stale versions, incomplete acknowledgments, blank reviewers, and guardrail failures. A second session cannot finalize the same document twice.
5. Download text or PDF. Draft exports begin with the exact draft label. Reviewed exports include the reviewer name. View saved handoffs in **History** and the encounter's review events in **Audit trail**.

To see the guardrails reject a draft in the frontend, open **Test the guardrails** beneath the download buttons. Load an example that removes the draft label or a source-reported critical alert, edit the full test draft if desired, then select **Run guardrail checks**. The test copy is never saved to the handoff or audit log. The missing-alert example is available only for encounters with a critical lab alert.
An empty test draft fails the document-content check. Critical alert preservation is marked **not applicable** if the selected source record has no critical alert; medication wording shows **none detected** if the draft contains no medication-change instruction. The selected example only changes the text box after **Load example** is clicked.
The validator also requires exact source-linked follow-up lines in the **Items for follow-up** section. For patient_001, changing `Pending: Chest X-ray report [order_001]` to `Pending: Chest blood test report [order_001]` fails, even if the source ID stays the same. It does not verify every free-text claim in the narrative.

## Architecture

| Component | Implementation |
|---|---|
| Streamlit | Patient selection, source viewer, narrative editor, review, downloads, history and audit in `app.py` |
| MCP | Two local stdio servers. The EHR server reads structured encounter JSON. The read-only filesystem server reads scoped progress notes and checks patient/encounter identity. |
| LangChain | Tool wrappers retrieve the encounter snapshot and extract labs, active medications and vital trends. |
| LangGraph | Ingest and hash a source snapshot, run three branches, join, draft, interrupt for review, validate and finalize. |
| PydanticAI | A local Ollama agent in `src/drafting.py` generates a typed `DraftNarrative` in model mode. The agent writes the summary only; it never sets the review status. |
| Pydantic | `HandoffDoc` validates the final summary, critical items, pending items, acknowledgment status and other document metadata. Python assembles these fields from the reviewed state and source records. |
| Python service | Validate edits, enforce expected versions, resume the review stage, and commit the final handoff and review event together. |
| SQLite | Persists source snapshots, the graph state at the review boundary, saved narrative, acknowledgments, final documents and hash-linked audit events. |

LangGraph uses an in-memory execution checkpointer within each run. SQLite stores the complete state needed to reconstruct the interrupted **review stage** after restart. Generation before that boundary must be retried after a crash. Finalization uses the persisted snapshot from the reviewed draft. Select **Create handoff** to capture a fresh source snapshot. Source records use project-specific JSON inspired by EHR concepts. They are not certified FHIR resources.

The database defaults to `runtime/shiftcare.db`. Set `SHIFTCARE_DB` to select another file. Review names are self-reported. Audit triggers prevent event update/delete operations over the normal database interface, and reading the log checks its hash chain. Someone with filesystem ownership can replace or truncate the database. This is a local educational audit, not verified clinical identity or tamper-proof storage.

## Evaluation

```bash
python -m pytest -q
python eval/run_eval.py
python eval/run_eval.py --mode ollama
```

The evaluator uses a temporary database and a simulated reviewer. It compares results with student-authored ground truth for 15 synthetic encounters. It reports per-case missing and extra critical lab items, aggregate precision/recall, and exact source alert preservation in draft and final text. These metrics concern explicitly flagged lab records. They do not assess diagnosis, clinical completeness, or the factual accuracy of a generated narrative. The medication-language check is heuristic. Reviewers must compare all narrative claims with the source snapshot.

The template benchmark passed 15 of 15 cases in the development environment. Live Ollama inference requires a running local service. PDF downloads render the stored document as paginated images, preserving its layout but producing non-searchable PDF text. Use the text download for searchable content.

## Project files

- `app.py`, `.streamlit/config.toml` — main interface and theme.
- `src/service.py`, `src/graph.py`, `src/drafting.py` — transactions, workflow and PydanticAI generation.
- `src/retrieval.py`, `src/tools.py`, `mcp_servers/` — MCP transport and source tools.
- `src/schemas.py`, `src/guardrails.py`, `src/document.py` — typed data, validation and exports.
- `data/`, `eval/`, `tests/` — fictional records, expected results, evaluator and automated tests.
- `frontend/` — earlier JavaScript prototype, retained for reference. Streamlit is the application entry point.
