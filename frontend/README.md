# ShiftCare frontend

A complete, dependency-free frontend demo for the Clinical Note Summarizer with Safety Handoff project. Implements the existing ShiftCare design system: teal actions, white panels, restrained status colors, and responsive layouts.

## Open the app

From the project directory:

```bash
cd frontend
npm run dev
```

Visit http://localhost:5173. No install step is required; the server uses Node built-ins. If the port is busy, use `PORT=5174 npm run dev`.

You can also open `frontend/index.html` directly in a browser. The app uses relative CSS and JavaScript paths and does not need API requests. Browser storage support for local files depends on the browser; a storage failure falls back to session-only state.

## Demo workflow

1. Search or filter the synthetic patient on Overview.
2. Open the handoff workspace.
3. Browse Notes, Labs, Medications, Vitals, and Orders.
4. Prepare the demo draft and edit its four sections.
5. Acknowledge each of the four review items; source links open the related record.
6. Enter a reviewer name and confirm review. Finalize then becomes available.
7. Confirm finalization. The reviewed snapshot appears in Handoff history.
8. Export plain text or use Print / Save PDF for the reviewed handoff.

Edits invalidate review confirmation. Finalized drafts are read only. Starting a new draft preserves finalized history. Settings can reset the local demo workspace.

## Scope

- One synthetic patient snapshot, matching `../data/patients/patient_001.json` and the accompanying progress note. Display fixtures are embedded in `app.js` so the frontend works without a backend.
- Draft preparation uses an explicit fixed demo template; it does not call an LLM.
- Browser-local persistence for drafts, checklist decisions, finalized snapshots, and activity events.
- History snapshots are copied when finalized, so later edits do not change them.
- The profile is a demo label. Authentication and clinical integrations are not connected.
- The activity log is a local demonstration, not a secure production audit trail.
- Print / Save PDF uses the browser print dialog; it does not silently generate a PDF file.

## Files

- `index.html`: document shell
- `styles.css`: responsive ShiftCare design and print styles
- `app.js`: views, demo fixtures, review workflow, local state, export
- `server.mjs`: optional static development server

## Verification

`npm run check` validates JavaScript syntax. A Node VM smoke check verified dashboard rendering, source-tab output, patient filtering, review gating, edit invalidation, finalization, immutable history snapshots, activity output, print content, and HTML escaping.

Interactive browser rendering and responsive visual checks could not be completed in the restricted agent environment: local server binding was denied, and browser navigation to local files was blocked.
