'use strict';

// Frontend-only fixtures. No clinical inference or model call happens in this demo.
const patient = {
  id: 'patient_001', name: 'Demo Patient One', initials: 'D1', age: 58,
  encounter: 'encounter_001', admission: 'Fever and cough under evaluation',
  handoff: '11 Dec 2026 · 20:00 IST',
};
const sections = [
  ['situation', 'Situation', '58-year-old synthetic patient admitted for evaluation of fever and cough. Evening progress note reports increased tiredness.'],
  ['background', 'Background', 'Allergy history is unverified. One fictional active medication is listed: Medication A. Chest X-ray report is pending.'],
  ['assessment', 'Observations', 'Recorded temperature increased from 38.1°C at 16:00 to 38.7°C at 19:00. Heart rate increased from 96 to 108 bpm. Oxygen saturation decreased from 96% to 92%, both on room air. White blood cell count is reported high: 14.2 × 10⁹/L (recorded reference range 4.0–11.0). These observations do not establish a diagnosis.'],
  ['followup', 'Items for the receiving team', 'Review the recorded vital trend and reported lab flag. Verify allergy history and follow up the pending chest X-ray report. Clinical assessment and any treatment decisions require a qualified clinician.'],
];
const flags = [
  { id: 'vitals', title: 'Change in recorded vital signs', detail: 'SpO₂ 96% → 92% on room air; temperature 38.1°C → 38.7°C; heart rate 96 → 108 bpm.', source: 'vitals', ref: 'vitals_001 · vitals_002', level: 'red', badge: 'Review trend' },
  { id: 'lab', title: 'Reported high white blood cell count', detail: '14.2 × 10⁹/L. The source record lists a reference range of 4.0–11.0 and a high flag.', source: 'labs', ref: 'lab_001', level: 'amber', badge: 'Source flagged' },
  { id: 'allergy', title: 'Allergy history requires verification', detail: 'The allergy list is empty, but its status is unknown. This does not mean “no known allergies.”', source: 'notes', ref: 'note_001 · patient record', level: 'amber', badge: 'Unverified' },
  { id: 'order', title: 'Chest X-ray report pending', detail: 'Ordered at 17:00. Still documented as pending in the 19:15 progress note.', source: 'orders', ref: 'order_001 · note_001', level: 'amber', badge: 'Pending' },
];
const paths = {
  pulse: '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  document: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6M8 13h8M8 17h5"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  shield: '<path d="M12 3 4 6v6c0 5 8 9 8 9s8-4 8-9V6z"/><path d="m8.5 12 2.5 2.5 4.5-5"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M22 21v-2a4 4 0 0 0-3-3.87"/><circle cx="9" cy="7" r="4"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
  alert: '<path d="m10.3 3.9-8 14a2 2 0 0 0 1.7 3h16a2 2 0 0 0 1.7-3l-8-14a2 2 0 0 0-3.4 0zM12 9v4M12 17h.01"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/>',
  arrow: '<path d="M5 12h14m-5-5 5 5-5 5"/>',
  back: '<path d="M19 12H5m5-5-5 5 5 5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7h.01"/>',
  settings: '<path d="M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8"/><path d="m10 3-1 3-3 1-3 3v4l3 1 1 3 3 3h4l1-3 3-1 3-3v-4l-3-1-1-3-3-3z"/>',
  download: '<path d="M12 3v12m-4-4 4 4 4-4M4 16v4h16v-4"/>',
  external: '<path d="M14 3h7v7m0-7-10 10M10 3H4v17h16v-6"/>',
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  refresh: '<path d="M20 7v5h-5M4 17v-5h5"/><path d="M6 6a8 8 0 0 1 14 6M4 12a8 8 0 0 0 14 6"/>',
  edit: '<path d="m16 3 5 5-12 12-6 1 1-6zM13 6l5 5"/>',
};
const icon = name => `<svg viewBox="0 0 24 24" aria-hidden="true">${paths[name] || paths.document}</svg>`;
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const STORAGE = 'shiftcare-demo-v1';
const emptyState = () => ({ draft: null, reviewed: [], reviewer: '', confirmed: false, approved: null, history: [], events: [] });
let state = emptyState();
let storageAvailable = true;
try {
  const saved = JSON.parse(localStorage.getItem(STORAGE) || 'null');
  if (saved && Array.isArray(saved.history) && Array.isArray(saved.events) && Array.isArray(saved.reviewed)) {
    state = { ...emptyState(), ...saved };
    if (state.draft && !sections.every(([key]) => typeof state.draft[key] === 'string')) state = emptyState();
  }
} catch { storageAvailable = false; }
let activeTab = 'notes';
let generating = false;
let toastTimer;
function save() {
  try { localStorage.setItem(STORAGE, JSON.stringify(state)); }
  catch { if (storageAvailable) toast('Browser storage is unavailable. Changes will last for this session.'); storageAvailable = false; }
}
function toast(message) {
  const el = document.querySelector('#toast'); el.textContent = message; el.classList.add('show');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => el.classList.remove('show'), 3500);
}
function record(action) { state.events.unshift({ action, at: new Date().toISOString() }); save(); }
function displayTime(at) { return new Date(at).toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', timeZoneName: 'short' }); }
function route() { return ['dashboard', 'workspace', 'history', 'activity', 'settings'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'dashboard'; }
const status = () => state.approved ? '<span class="badge green">Approved</span>' : state.draft ? '<span class="badge amber">Awaiting review</span>' : '<span class="badge">Not started</span>';
function layout(view) {
  const current = route();
  const names = { dashboard: 'Patient overview', workspace: 'Handoff workspace', history: 'Handoff history', activity: 'Activity log', settings: 'Settings' };
  return `<div class="shell"><aside class="sidebar" id="sidebar"><a class="brand" href="#dashboard"><span class="brand-mark">${icon('pulse')}</span>ShiftCare</a><div class="brand-sub">CLINICAL HANDOFF</div><div class="nav-label">Workspace</div><nav class="nav" aria-label="Main navigation">${[['dashboard', 'grid', 'Overview'], ['workspace', 'document', 'Handoff workspace'], ['history', 'clock', 'Handoff history'], ['activity', 'shield', 'Activity log']].map(([id, glyph, label]) => `<a href="#${id}" class="${current === id ? 'active' : ''}" ${current === id ? 'aria-current="page"' : ''}>${icon(glyph)}${label}${id === 'workspace' ? '<span class="count">1</span>' : ''}</a>`).join('')}</nav><div class="side-bottom"><div class="demo-box"><strong>${icon('shield')} A safe space to learn</strong>All patient records are synthetic. Human review is required for every handoff.</div><nav class="nav" aria-label="Settings"><a href="#settings" class="${current === 'settings' ? 'active' : ''}">${icon('settings')}Settings</a></nav><div class="profile"><span class="avatar">RJ</span><div><strong>Ritesh Jadhav</strong><small>Student workspace</small></div></div></div></aside><div class="main-wrap"><header class="topbar"><div class="row"><button class="icon-btn menu-toggle" data-action="menu" aria-label="Toggle navigation" aria-expanded="false">${icon('menu')}</button><div class="breadcrumb"><span>Workspace</span><span>/</span><strong>${names[current]}</strong></div></div><div class="top-right"><span class="environment"><span class="dot"></span>Demo environment</span><span class="separator"></span><span class="date">11 December 2026</span><button class="icon-btn" data-action="about" aria-label="About this demo">${icon('info')}</button><span class="avatar">RJ</span></div></header><main id="main" tabindex="-1">${view}<footer class="footer"><span>ShiftCare · Thoughtful handoffs. Safer transitions.</span><span>Synthetic data only · Frontend demonstration</span></footer></main></div></div>`;
}
const notice = () => `<div class="notice">${icon('shield')}<span><strong>Educational demo.</strong> You’re viewing fictional patient data. Handoff drafts must be reviewed before finalizing.</span></div>`;
function head(eyebrow, title, subtitle, action = '') { return `<div class="page-head"><div><div class="eyebrow">${eyebrow}</div><h1>${title}</h1><p>${subtitle}</p></div>${action}</div>`; }
function stat(label, number, foot, glyph, color = '') { return `<div class="stat"><div class="stat-top"><span>${label}</span><span class="stat-icon ${color}">${icon(glyph)}</span></div><div class="stat-number">${number}</div><div class="stat-foot">${foot}</div></div>`; }
function patientRow() {
  return `<tr><td><div class="patient-cell"><span class="avatar">D1</span><div><strong>${patient.name}</strong><small>patient_001 · 58 years</small></div></div></td><td>${patient.admission}<div class="small" style="margin-top:6px">encounter_001</div></td><td><span class="badge amber">${icon('alert')}4 review items</span></td><td>${status()}</td><td><button class="text-link" data-action="open">Open handoff ${icon('arrow')}</button></td></tr>`;
}
function dashboard() {
  const latest = state.events[0];
  return head('Your workspace', 'Every detail. A clearer handoff.', 'Review your patients, bring the important details forward, and hand over with confidence.', `<button class="btn primary" data-action="open">${icon('plus')}Create handoff</button>`) + notice() +
    `<div class="stats">${stat('Patients in this demo', '1', 'One synthetic encounter', 'users', 'teal')}${stat('Awaiting review', state.draft && !state.approved ? '1' : '0', state.draft ? 'Draft prepared for review' : 'Create a draft to get started', 'document', 'amber')}${stat('Items to review', state.approved ? '0' : '4', state.approved ? 'All demo items acknowledged' : 'Across labs, vitals & follow-up', 'alert', 'red')}${stat('Approved handoffs', state.history.length, 'Saved in this browser', 'check', 'teal')}</div>
    <section class="panel"><div class="panel-head"><div><h2>Patient overview <span class="badge" style="margin-left:6px">1 patient</span></h2><p>Your current patient and handoff status at a glance.</p></div><span class="badge teal">Synthetic records</span></div><div class="toolbar"><label class="search">${icon('search')}<input id="patient-search" placeholder="Search patient name or ID…" aria-label="Search patients" /></label><select id="status-filter" aria-label="Filter by handoff status"><option value="all">All statuses</option><option value="not-started">Not started</option><option value="review">Awaiting review</option><option value="approved">Approved</option></select></div><div class="table-scroll"><table><thead><tr><th>PATIENT</th><th>ADMISSION REASON</th><th>REVIEW ITEMS</th><th>HANDOFF STATUS</th><th></th></tr></thead><tbody id="patient-rows">${patientRow()}</tbody></table></div><div class="table-foot"><span id="patient-count">Showing 1 of 1 patient</span><span>Snapshot · 11 Dec, 20:00 IST</span></div></section>
    <div class="lower-grid"><section class="panel padded"><div class="row spread"><h2 class="section-title">A considered handoff, in three steps</h2>${icon('arrow')}</div><div class="steps"><div class="step"><span class="step-number">01</span><h3>Understand the record</h3><p>Read notes, labs, medications, and recent vital signs.</p></div><div class="step"><span class="step-number">02</span><h3>Prepare your handoff</h3><p>Organize the key details into a clear, editable draft.</p></div><div class="step"><span class="step-number">03</span><h3>Review and finalize</h3><p>Acknowledge each flagged item and confirm your review.</p></div></div></section><section class="panel padded"><div class="row spread"><h2 class="section-title">Recent activity</h2><a class="text-link" href="#activity">View log ${icon('arrow')}</a></div><div class="activity-item"><span class="activity-icon">${icon(latest ? 'document' : 'users')}</span><div><p>${latest ? esc(latest.action) : 'Your demo patient is ready to review.'}</p><time>${latest ? displayTime(latest.at) : 'Synthetic snapshot · 11 Dec 2026'}</time></div></div><div class="activity-item"><span class="activity-icon">${icon('shield')}</span><div><p>Human review is part of every handoff.</p><time>Nothing is finalized automatically</time></div></div></section></div>`;
}
function source() {
  if (activeTab === 'notes') return `<article class="source-note"><div class="source-meta"><span>PROGRESS NOTE</span><time>11 Dec · 19:15 IST</time></div><h3>Evening progress note</h3><p>Patient admitted for evaluation of fever and cough.</p><p>Patient reports feeling more tired this evening.</p><p>Chest X-ray report remains pending at the time of this note.</p><p>Allergy history has not yet been verified.</p><div class="source-meta"><span>note_001</span><span>encounter_001</span></div></article><p class="source-footer">This fictional note does not establish a diagnosis or recommend treatment.</p>`;
  if (activeTab === 'labs') return `<h3 class="mini-heading">Laboratory results</h3><div class="table-scroll"><table><thead><tr><th>TEST</th><th>VALUE</th><th>REFERENCE</th><th>SOURCE FLAG</th></tr></thead><tbody><tr><td>White blood cell count</td><td><strong>14.2 × 10⁹/L</strong></td><td>4.0–11.0</td><td><span class="badge amber">High</span></td></tr></tbody></table></div><p class="source-footer">lab_001 · Collected 11 Dec, 16:00 IST.<br>Range and flag are supplied by the synthetic source record.</p>`;
  if (activeTab === 'medications') return `<h3 class="mini-heading">Medication list</h3><article class="source-note"><div class="row spread"><strong style="font-size:12px">Medication A (fictional)</strong><span class="badge teal">Active</span></div><p>Last administered: 11 Dec, 18:00 IST</p><div class="source-meta"><span>medication_001</span></div></article><div class="source-warning">Dose, route, and frequency are not provided in the source. These details must not be inferred.</div><div class="source-warning"><strong>Allergy status: unknown.</strong> The empty allergy list requires verification.</div>`;
  if (activeTab === 'vitals') return `<h3 class="mini-heading">Recorded vital signs · room air</h3><div class="table-scroll"><table><thead><tr><th>OBSERVATION</th><th>16:00 IST</th><th>19:00 IST</th><th>CHANGE</th></tr></thead><tbody><tr><td>Temperature</td><td>38.1°C</td><td>38.7°C</td><td>+0.6°C</td></tr><tr><td>Heart rate</td><td>96 bpm</td><td>108 bpm</td><td>+12 bpm</td></tr><tr><td>Oxygen saturation</td><td>96%</td><td>92%</td><td>−4 percentage points</td></tr></tbody></table></div><div class="source-warning">A change in the recorded values is highlighted for human review. This demo does not assign a clinical diagnosis.</div><p class="source-footer">Sources: vitals_001 · vitals_002<br>Both readings recorded on 11 Dec 2026 with room air documented.</p>`;
  return `<h3 class="mini-heading">Pending orders</h3><article class="source-note"><div class="row spread"><strong style="font-size:12px">Chest X-ray report</strong><span class="badge amber">Pending</span></div><p>Ordered: 11 Dec, 17:00 IST</p><p>The 19:15 progress note confirms the report remains pending.</p><div class="source-meta"><span>order_001 · note_001</span></div></article>`;
}
function canApprove() { return state.draft && !state.approved && flags.every(f => state.reviewed.includes(f.id)) && state.reviewer.trim().length >= 2 && state.confirmed && sections.every(([key]) => state.draft[key].trim()); }
function workspace() {
  const approved = state.approved;
  return `<a class="back" href="#dashboard">${icon('back')}Back to overview</a>` + head('Patient handoff', 'The details that matter next.', 'Read the source, prepare the draft, and review every flagged item.', `<div class="row"><span class="badge teal">Frontend demo</span>${state.draft ? '<button class="btn" data-action="export">' + icon('download') + 'Export text</button>' : ''}</div>`) +
    (approved ? `<div class="success-banner">${icon('shield')}<strong>Handoff reviewed and finalized.</strong> Reviewed by ${esc(approved.reviewer)} · ${displayTime(approved.at)}.<br>This is a synthetic educational handoff saved in this browser.</div>` : '') +
    `<section class="panel patient-banner"><div class="row"><span class="avatar">D1</span><div><h2>${patient.name} <span class="badge" style="vertical-align:middle;margin-left:7px">Synthetic</span></h2><p>58 years · patient_001 · encounter_001</p></div></div><div><div style="font-size:12px;margin-bottom:7px">${patient.admission}</div><div class="small">Handoff snapshot · ${patient.handoff}</div></div>${status()}</section>
    <div class="workspace"><div><section class="panel"><div class="panel-head"><div><h2>Source records</h2><p>The evidence behind your handoff.</p></div><span class="badge">Read only</span></div><div class="tabs" role="tablist" aria-label="Patient source records">${[['notes','Notes'],['labs','Labs'],['medications','Medications'],['vitals','Vitals'],['orders','Orders']].map(([id, label]) => `<button id="tab-${id}" class="tab ${activeTab === id ? 'active' : ''}" role="tab" aria-selected="${activeTab === id}" aria-controls="source-panel" tabindex="${activeTab === id ? 0 : -1}" data-tab="${id}">${label}</button>`).join('')}</div><div class="source-content" id="source-panel" role="tabpanel" aria-labelledby="tab-${activeTab}" tabindex="0">${source()}</div></section><section class="panel" style="margin-top:20px"><div class="padded"><div class="row" style="color:var(--teal)">${icon('info')}<h2 class="section-title">Keep the source in sight</h2></div><p class="source-footer">The draft uses this single patient snapshot. Review flags link directly to the relevant records. Missing information stays explicitly marked as unknown.</p></div></section></div><div><section class="panel"><div class="panel-head"><div><h2>Handoff draft</h2><p>${approved ? 'Reviewed snapshot · editing is locked' : 'Structured, editable, and ready for your review.'}</p></div>${state.draft ? `<span class="badge ${approved ? 'green' : 'amber'}">${approved ? 'Finalized' : 'Draft'}</span>` : '<span class="badge">Not started</span>'}</div>${state.draft ? `<div class="editor">${sections.map(([id, label]) => `<label for="${id}">${label}</label><textarea id="${id}" data-section="${id}" ${approved ? 'readonly' : ''}>${esc(state.draft[id])}</textarea>`).join('')}<div class="row spread"><span class="saved-indicator">${storageAvailable ? 'Saved in this browser' : 'Session only'} · Demo template</span>${!approved ? '<button class="text-link" data-action="regenerate">' + icon('refresh') + 'Reset draft</button>' : ''}</div></div>` : `<div class="draft-empty"><div class="draft-icon">${icon('document')}</div><h3>A clear starting point.</h3><p>Prepare a sample handoff from this synthetic record, then edit and review it yourself.</p><button class="btn primary" data-action="generate" ${generating ? 'disabled' : ''}>${icon('plus')}${generating ? 'Preparing sample…' : 'Prepare demo draft'}</button><p class="local-note">Uses a fixed demo template. AI generation will be connected later.</p></div>`}</section>
    ${state.draft ? `<section class="panel review-panel"><div class="panel-head"><div><h2>Review before you hand over</h2><p>Check each item against its source record.</p></div><span id="review-progress" class="review-progress">${state.reviewed.length} / 4 reviewed</span></div>${flags.map(f => `<div class="flag"><input type="checkbox" id="flag-${f.id}" data-review="${f.id}" ${state.reviewed.includes(f.id) ? 'checked' : ''} ${approved ? 'disabled' : ''}/><div style="flex:1"><label for="flag-${f.id}"><strong>${f.title}</strong><p>${f.detail}</p></label><button class="text-link" data-source="${f.source}">${f.ref} ${icon('external')}</button></div><span class="badge ${f.level}">${f.badge}</span></div>`).join('')}${!approved ? `<div class="approval"><label class="field-label" for="reviewer">Reviewer name</label><input class="input" id="reviewer" placeholder="Enter your name" autocomplete="name" value="${esc(state.reviewer)}"/><label class="confirm"><input type="checkbox" id="confirm-review" ${state.confirmed ? 'checked' : ''}/><span>I reviewed the source records, all four flagged items, and the handoff text. I understand this is an educational demonstration.</span></label><div class="approval-actions"><button class="btn" data-action="save">Save draft</button><button id="approve-button" class="btn primary" data-action="approve" ${canApprove() ? '' : 'disabled'}>${icon('check')}Finalize handoff</button></div><p class="local-note" id="approval-hint">${canApprove() ? 'Ready to finalize.' : 'Review all 4 items, enter your name, and confirm review to finalize.'}</p></div>` : `<div class="approval"><div class="row wrap"><button class="btn" data-action="print">${icon('download')}Print / Save PDF</button><button class="btn" data-action="new-draft">${icon('edit')}Start a new draft</button></div></div>`}</section>` : ''}</div></div>${printView()}`;
}
function printView(snapshot = state) {
  if (!snapshot.draft) return '';
  return `<article class="print-only"><h1>ShiftCare · Clinical Handoff</h1><small>SYNTHETIC EDUCATIONAL RECORD · ${snapshot.approved ? 'Reviewed' : 'Unreviewed draft'}</small><p><strong>${patient.name}</strong> · Age 58 · patient_001<br>Encounter: encounter_001<br>Snapshot: ${patient.handoff}</p>${sections.map(([key, label]) => `<h2>${label}</h2><p>${esc(snapshot.draft[key])}</p>`).join('')}<h2>Review record</h2><p>${snapshot.approved ? `Reviewed by ${esc(snapshot.approved.reviewer)} · ${displayTime(snapshot.approved.at)}` : 'Not finalized. Human review pending.'}</p><small>Sources: note_001, lab_001, medication_001, vitals_001, vitals_002, order_001. This demo is not clinical advice.</small></article>`;
}
function historyView() {
  return head('Your records', 'Handoff history', 'Reviewed handoffs, preserved as snapshots in this browser.') + notice() + `<section class="panel"><div class="panel-head"><div><h2>Finalized handoffs</h2><p>${state.history.length} reviewed snapshot${state.history.length === 1 ? '' : 's'}</p></div><span class="badge">Local demo history</span></div>${state.history.length ? `<div class="table-scroll"><table><thead><tr><th>PATIENT</th><th>REVIEWER</th><th>FINALIZED</th><th>STATUS</th><th></th></tr></thead><tbody>${state.history.map((item, i) => `<tr><td><div class="patient-cell"><span class="avatar">D1</span><div><strong>${patient.name}</strong><small>patient_001 · Version ${state.history.length - i}</small></div></div></td><td>${esc(item.approved.reviewer)}</td><td>${displayTime(item.approved.at)}</td><td><span class="badge green">Reviewed</span></td><td><button class="text-link" data-history="${i}">View handoff ${icon('arrow')}</button></td></tr>`).join('')}</tbody></table></div>` : `<div class="empty">${icon('clock')}<h3>Your handoff history starts here.</h3><p>Finalized handoffs will appear after you complete the review.</p><button class="btn primary" data-action="open">Open workspace ${icon('arrow')}</button></div>`}</section><div id="history-print"></div>`;
}
function activityView() { return head('Transparency', 'Activity log', 'A browser-local record of draft creation, review, and finalization.') + `<div class="notice">${icon('info')}<span>This is a demo activity log stored in your browser. A secure server-side audit trail will be added with the backend.</span></div><section class="panel"><div class="panel-head"><h2>Workspace activity</h2><span class="badge">${state.events.length} events</span></div>${state.events.length ? `<div class="timeline">${state.events.map(event => `<div class="timeline-row"><strong>${esc(event.action)}</strong><p>patient_001 · encounter_001</p><time>${displayTime(event.at)}</time></div>`).join('')}</div>` : `<div class="empty">${icon('shield')}<h3>No activity yet.</h3><p>Prepare your first demo draft to begin.</p><button class="btn primary" data-action="open">Open workspace ${icon('arrow')}</button></div>`}</section>`; }
function settingsView() { return head('Workspace preferences', 'Settings', 'Understand and manage your demo workspace.') + `<div class="settings-grid"><section class="panel padded"><h2 class="section-title">About this workspace</h2><p><strong>ShiftCare · Clinical Handoff</strong><br>A frontend demonstration using one fictional patient record. Source records are a fixed snapshot from 11 December 2026.</p><p>Drafts use a sample template. AI generation, MCP tools, authentication, and backend persistence will be connected later.</p><span class="badge teal">Synthetic data only</span></section><section class="panel padded"><h2 class="section-title">Browser storage</h2><p>Your draft, review checklist, finalized snapshots, and activity log are stored in this browser${storageAvailable ? '.' : ' when available. Storage is currently unavailable.'} Clearing browser data removes them.</p><p>Resetting clears the demo history and returns the patient to the initial state.</p><button class="btn" data-action="reset">${icon('refresh')}Reset demo workspace</button></section></div>`; }
function render() {
  const views = { dashboard, workspace, history: historyView, activity: activityView, settings: settingsView };
  document.querySelector('#app').innerHTML = layout(views[route()]());
  document.title = `ShiftCare · ${{ dashboard: 'Overview', workspace: 'Handoff workspace', history: 'History', activity: 'Activity log', settings: 'Settings' }[route()]}`;
}
function navigate(view) { if (route() === view) render(); else location.hash = view; }
function updateApproval() {
  const button = document.querySelector('#approve-button');
  if (button) button.disabled = !canApprove();
  const progress = document.querySelector('#review-progress');
  if (progress) progress.textContent = `${state.reviewed.length} / 4 reviewed`;
  const hint = document.querySelector('#approval-hint');
  if (hint) hint.textContent = canApprove() ? 'Ready to finalize.' : 'Review all 4 items, enter your name, and confirm review to finalize.';
}
function filterPatients() {
  const query = document.querySelector('#patient-search').value.trim().toLowerCase();
  const filter = document.querySelector('#status-filter').value;
  const current = state.approved ? 'approved' : state.draft ? 'review' : 'not-started';
  const match = `${patient.name} ${patient.id}`.toLowerCase().includes(query) && (filter === 'all' || filter === current);
  document.querySelector('#patient-rows').innerHTML = match ? patientRow() : '<tr><td colspan="5"><div class="empty">No patients match your search or status filter.</div></td></tr>';
  document.querySelector('#patient-count').textContent = `Showing ${match ? 1 : 0} of 1 patient`;
}
let modalConfirm = null;
function modal(title, body, confirmLabel, onConfirm) {
  modalConfirm = onConfirm || null;
  const dialog = document.querySelector('#modal');
  dialog.innerHTML = `<h2 id="modal-title">${title}</h2>${body}<div class="row"><button class="btn" data-action="close-modal">${confirmLabel ? 'Cancel' : 'Close'}</button>${confirmLabel ? `<button class="btn primary" data-action="confirm-modal">${confirmLabel}</button>` : ''}</div>`;
  dialog.setAttribute('aria-labelledby', 'modal-title'); dialog.showModal();
}
function draftTemplate() { return Object.fromEntries(sections.map(([key, , value]) => [key, value])); }
function prepare() {
  if (generating) return;
  generating = true; render();
  setTimeout(() => { state.draft = draftTemplate(); state.reviewed = []; state.confirmed = false; state.approved = null; generating = false; record('Demo handoff draft prepared from the synthetic patient snapshot.'); render(); toast('Demo draft prepared. Review and edit before finalizing.'); }, 450);
}
function exportText(snapshot = state) {
  if (!snapshot.draft) return;
  const content = `SHIFTCARE — SYNTHETIC EDUCATIONAL HANDOFF\n${snapshot.approved ? 'Reviewed' : 'UNREVIEWED DRAFT'}\n${patient.name} | patient_001 | encounter_001\nSnapshot: ${patient.handoff}\n\n` + sections.map(([key, label]) => `${label.toUpperCase()}\n${snapshot.draft[key]}\n`).join('\n') + `\n${snapshot.approved ? `Reviewed by ${snapshot.approved.reviewer} at ${snapshot.approved.at}` : 'Human review pending.'}\nSources: note_001, lab_001, medication_001, vitals_001, vitals_002, order_001.\nEducational demo; not clinical advice.\n`;
  const url = URL.createObjectURL(new Blob([content], { type: 'text/plain;charset=utf-8' }));
  const a = document.createElement('a'); a.href = url; a.download = `ShiftCare_patient_001_${snapshot.approved ? 'reviewed' : 'draft'}.txt`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  record('Handoff exported as a text file.'); toast('Handoff exported.');
}
document.addEventListener('input', event => {
  const el = event.target;
  if (el.id === 'patient-search') return filterPatients();
  if (el.dataset.section && !state.approved) { state.draft[el.dataset.section] = el.value; state.confirmed = false; const confirm = document.querySelector('#confirm-review'); if (confirm) confirm.checked = false; save(); updateApproval(); }
  if (el.id === 'reviewer' && !state.approved) { state.reviewer = el.value; save(); updateApproval(); }
});
document.addEventListener('change', event => {
  const el = event.target;
  if (el.id === 'status-filter') return filterPatients();
  if (el.dataset.review && !state.approved) {
    const id = el.dataset.review;
    state.reviewed = el.checked ? [...new Set([...state.reviewed, id])] : state.reviewed.filter(value => value !== id);
    state.confirmed = false; document.querySelector('#confirm-review').checked = false;
    record(`${el.checked ? 'Acknowledged' : 'Reopened'} review item: ${flags.find(f => f.id === id).title}.`); updateApproval();
  }
  if (el.id === 'confirm-review' && !state.approved) { state.confirmed = el.checked; save(); updateApproval(); }
});
document.addEventListener('keydown', event => {
  if (!event.target.matches('[role="tab"]')) return;
  const tabs = [...document.querySelectorAll('[role="tab"]')];
  let index = tabs.indexOf(event.target);
  if (event.key === 'ArrowRight') index = (index + 1) % tabs.length;
  else if (event.key === 'ArrowLeft') index = (index - 1 + tabs.length) % tabs.length;
  else if (event.key === 'Home') index = 0;
  else if (event.key === 'End') index = tabs.length - 1;
  else return;
  event.preventDefault(); activeTab = tabs[index].dataset.tab; render(); document.querySelector(`#tab-${activeTab}`).focus();
});
document.addEventListener('click', event => {
  const target = event.target.closest('[data-action], [data-tab], [data-source], [data-history]');
  if (!target) return;
  if (target.dataset.tab) { activeTab = target.dataset.tab; render(); document.querySelector(`#tab-${activeTab}`).focus(); return; }
  if (target.dataset.source) { activeTab = target.dataset.source; render(); document.querySelector('#source-panel').scrollIntoView({ behavior: 'smooth', block: 'center' }); document.querySelector('#source-panel').focus({ preventScroll: true }); return; }
  if (target.dataset.history !== undefined) {
    const index = Number(target.dataset.history); const snapshot = state.history[index];
    modal('Reviewed handoff', `<p>${esc(patient.name)} · ${esc(snapshot.approved.reviewer)} · ${displayTime(snapshot.approved.at)}</p>${sections.map(([key, label]) => `<h3 style="font-size:12px">${label}</h3><p style="white-space:pre-wrap">${esc(snapshot.draft[key])}</p>`).join('')}<div class="row"><button class="btn" data-action="history-export" data-index="${index}">${icon('download')}Export text</button><button class="btn" data-action="history-print" data-index="${index}">Print / PDF</button></div>`); return;
  }
  switch (target.dataset.action) {
    case 'open': navigate('workspace'); break;
    case 'generate': prepare(); break;
    case 'save': record('Handoff draft saved.'); toast(storageAvailable ? 'Draft saved in this browser.' : 'Draft kept for this session.'); break;
    case 'regenerate': modal('Reset the draft text?', '<p>This replaces your edits with the original demo template and clears the review checklist. Your finalized history stays available.</p>', 'Reset draft', () => { state.draft = draftTemplate(); state.reviewed = []; state.confirmed = false; record('Draft reset to the demo template.'); render(); toast('Draft reset.'); }); break;
    case 'new-draft': modal('Start a new draft?', '<p>Your finalized handoff stays in history. A fresh draft will require a new review.</p>', 'Start new draft', () => { state.draft = null; state.approved = null; state.reviewed = []; state.confirmed = false; record('Started a new handoff draft.'); render(); }); break;
    case 'approve':
      if (!canApprove()) return;
      modal('Finalize this handoff?', `<p>You are finalizing this synthetic handoff as <strong>${esc(state.reviewer.trim())}</strong>. All four review items have been acknowledged. A reviewed snapshot will be saved in your browser.</p>`, 'Finalize handoff', () => {
        if (!canApprove()) return;
        state.approved = { reviewer: state.reviewer.trim(), at: new Date().toISOString() };
        state.history.unshift({ draft: { ...state.draft }, approved: { ...state.approved }, reviewed: [...state.reviewed] });
        record(`Handoff finalized after review by ${state.approved.reviewer}.`); render(); window.scrollTo({ top: 0, behavior: 'smooth' }); toast('Reviewed handoff saved to history.');
      }); break;
    case 'export': exportText(); break;
    case 'history-export': exportText(state.history[Number(target.dataset.index)]); break;
    case 'history-print': document.querySelector('#history-print').innerHTML = printView(state.history[Number(target.dataset.index)]); document.querySelector('#modal').close(); window.print(); break;
    case 'print': window.print(); break;
    case 'about': modal('About ShiftCare', '<p>ShiftCare helps organize patient information for shift handoffs. This frontend demo uses fictional records, a fixed sample draft, and a mandatory review checklist.</p><p>No patient information is sent to an AI service. Backend integrations will be added after the frontend.</p>'); break;
    case 'menu': { const open = document.querySelector('#sidebar').classList.toggle('open'); target.setAttribute('aria-expanded', String(open)); break; }
    case 'close-modal': document.querySelector('#modal').close(); break;
    case 'confirm-modal': { const callback = modalConfirm; document.querySelector('#modal').close(); modalConfirm = null; if (callback) callback(); break; }
    case 'reset': modal('Reset this demo workspace?', '<p>This clears drafts, review decisions, finalized history, and activity in this browser. The original synthetic patient record stays available.</p>', 'Reset workspace', () => { state = emptyState(); save(); render(); toast('Demo workspace reset.'); }); break;
  }
});
window.addEventListener('hashchange', () => { render(); window.scrollTo(0, 0); });
render();
