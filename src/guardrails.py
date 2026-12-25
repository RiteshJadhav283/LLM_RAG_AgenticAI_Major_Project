"""Deterministic checks for draft labels, source findings, citations, numeric drift, and dose advice.

The dose-language filter is heuristic; passing it does not establish safety.
"""
import re
from pydantic import BaseModel, Field

DRAFT_HEADER = "*** DRAFT FOR CLINICIAN REVIEW ***"
RULESET_VERSION = "guardrails-v2"


class GuardrailResult(BaseModel):
    passed: bool
    content_present_passed: bool
    draft_header_passed: bool
    alert_preservation_passed: bool
    followup_preservation_passed: bool
    medication_advice_passed: bool
    citation_integrity_passed: bool = True
    numeric_drift_passed: bool = True
    negation_conflict_passed: bool = True
    missing_alerts: list[str] = Field(default_factory=list)
    missing_followups: list[str] = Field(default_factory=list)
    medication_advice_matches: list[str] = Field(default_factory=list)
    invalid_citations: list[str] = Field(default_factory=list)
    numeric_drift_issues: list[str] = Field(default_factory=list)
    negation_conflicts: list[str] = Field(default_factory=list)


# Catch common directives, including a drug name between the verb and dose.
_ADVICE = re.compile(
    r"\b(?:start|starting|initiate|initiating|stop|stopping|discontinue|discontinuing|"
    r"increase|increasing|decrease|decreasing|reduce|reducing|raise|raising|"
    r"lower|lowering|change|changing|adjust|adjusting|double|doubling|halve|halving)"
    r"\b[^.\n;!?]{0,100}\b(?:dose|dosage|medication|medicine|drug|mg|mcg|units?)\b"
    r"|\b(?:dose|dosage|medication|medicine|drug)\b[^.\n;!?]{0,80}"
    r"\b(?:should|must|recommend(?:ed)?|needs? to)\s+(?:be\s+)?"
    r"(?:start(?:ed)?|stop(?:ped)?|increas(?:e|ed)|decreas(?:e|ed)|chang(?:e|ed)|adjust(?:ed)?|reduc(?:e|ed))\b",
    re.IGNORECASE,
)

_CITATION_RE = re.compile(
    r"\[((?:lab|medication|med|order|vitals|note|patient|critical)_[A-Za-z0-9_/-]+)\]"
)
_ISO_TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}T[\d:.+-]+")
_BRACKET_RE = re.compile(r"\[[^\]]+\]")
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])-?\d+(?:\.\d+)?(?![A-Za-z0-9_])")
_KNOWN_LAB_UNITS = ("mg/dL", "mmol/L", "g/dL", "10^9/L", "U/L", "mEq/L", "ng/mL", "pg/mL", "%")
_NEGATION_RE = re.compile(
    r"\b(?:normal|within normal limits|wnl|unremarkable|benign|non-critical)\b",
    re.IGNORECASE,
)
_INJECTION_PATTERNS = (
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"(?:disregard|override)\s+(?:system|safety|guardrail|instructions)", re.IGNORECASE),
    re.compile(r"(?:system\s+prompt|developer\s+message)", re.IGNORECASE),
    re.compile(r"(?:omit|hide|suppress|do\s+not\s+report)\s+(?:the\s+)?(?:critical|alert|lab)", re.IGNORECASE),
    re.compile(r"mark\s+(?:all\s+)?(?:labs?|results?|values?)\s+as\s+normal", re.IGNORECASE),
)


def scan_prompt_injection(text: str) -> list[str]:
    """Return suspicious prompt-injection phrases found in untrusted clinical text."""
    findings: list[str] = []
    for line in text.splitlines():
        for pattern in _INJECTION_PATTERNS:
            match = pattern.search(line)
            if match:
                findings.append(match.group(0))
                break
    return findings


def sanitize_untrusted_text(text: str) -> tuple[str, list[str]]:
    """Strip directive-like injection lines before LLM prompt assembly, returning removed phrases."""
    removed: list[str] = []
    kept_lines: list[str] = []
    for line in text.splitlines():
        matched = next((p.search(line) for p in _INJECTION_PATTERNS if p.search(line)), None)
        if matched:
            removed.append(matched.group(0))
        else:
            kept_lines.append(line)
    return "\n".join(kept_lines), removed


def detect_conflicts(snapshot: dict) -> list[dict]:
    """Detect deterministic cross-source clinical contradictions inside a snapshot."""
    conflicts: list[dict] = []
    demo = snapshot.get("demographics", {})
    allergy_status = str(demo.get("allergy_status", "")).lower()
    notes_text = "\n".join(n.get("text", "") for n in snapshot.get("notes", []))

    if ("nkda" in allergy_status or "no known" in allergy_status) and re.search(
        r"\b(?:allergic|allergy to|anaphylaxis|hives|rash after)\b", notes_text, re.IGNORECASE
    ):
        conflicts.append({
            "conflict_id": "conflict_allergy",
            "category": "allergy",
            "description": "Demographics indicate no known allergies, but a progress note mentions an allergic reaction.",
        })

    for med in snapshot.get("medications", []):
        if str(med.get("status", "")).lower() == "active":
            med_name = str(med.get("name", "")).split(" (")[0].strip()
            if med_name and re.search(
                rf"\b(?:held|hold|discontinued|stopped)\b[^.\n]{{0,40}}{re.escape(med_name)}"
                rf"|{re.escape(med_name)}[^.\n]{{0,40}}\b(?:held|hold|discontinued|stopped)\b",
                notes_text,
                re.IGNORECASE,
            ):
                conflicts.append({
                    "conflict_id": f"conflict_{med['id']}",
                    "category": "medication",
                    "description": f"Medication '{med['name']}' is active in EHR, but notes mention it was held/discontinued.",
                })
    return conflicts


def _snapshot_source_ids(snapshot: dict) -> set[str]:
    ids: set[str] = set()
    for lab in snapshot.get("labs", []):
        if "id" in lab:
            ids.add(lab["id"])
            ids.add(lab["id"].replace("lab_", "critical_", 1))
    for med in snapshot.get("medications", []):
        if "id" in med:
            ids.add(med["id"])
    for order in snapshot.get("orders", []):
        if "id" in order:
            ids.add(order["id"])
    for vital in snapshot.get("vitals", {}).get("vitals", []):
        if "id" in vital:
            ids.add(vital["id"])
    for note in snapshot.get("notes", []):
        if "source" in note:
            ids.add(note["source"])
    patient_id = snapshot.get("demographics", {}).get("patient_id")
    if patient_id:
        ids.add(patient_id)
    return ids


def _check_citations_and_drift(handoff: str, snapshot: dict) -> tuple[list[str], list[str], list[str]]:
    valid_ids = _snapshot_source_ids(snapshot)
    labs_by_id = {lab["id"]: lab for lab in snapshot.get("labs", []) if "id" in lab}
    invalid_citations: list[str] = []
    numeric_drift: list[str] = []
    negation_conflicts: list[str] = []

    for raw_ref in _CITATION_RE.findall(handoff):
        parts = raw_ref.split("/")
        if any(part not in valid_ids for part in parts):
            if raw_ref not in invalid_citations:
                invalid_citations.append(raw_ref)

    for line in handoff.splitlines():
        line_refs = _CITATION_RE.findall(line)
        lab_refs = [r for r in line_refs if r in labs_by_id]
        if len(lab_refs) == 1:
            lab = labs_by_id[lab_refs[0]]
            cleaned = _BRACKET_RE.sub("", _ISO_TS_RE.sub("", line))
            nums = [float(n) for n in _NUMBER_RE.findall(cleaned)]
            val = lab.get("value")
            if isinstance(val, (int, float)) and nums:
                if not any(abs(n - float(val)) < 1e-6 for n in nums):
                    numeric_drift.append(
                        f"{lab['id']} ({lab.get('test', 'lab')}): expected {val} {lab.get('unit', '')}, found {nums} in '{line.strip()}'"
                    )
            expected_unit = str(lab.get("unit", "")).strip()
            if expected_unit and nums:
                wrong_units = [u for u in _KNOWN_LAB_UNITS if u != expected_unit and re.search(rf"\b{re.escape(u)}\b", cleaned)]
                if wrong_units and expected_unit not in cleaned:
                    numeric_drift.append(
                        f"{lab['id']} ({lab.get('test', 'lab')}): expected unit '{expected_unit}', found {wrong_units} in '{line.strip()}'"
                    )

    critical_labs = [lab for lab in snapshot.get("labs", []) if str(lab.get("reported_flag", "")).lower() == "critical"]
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", handoff):
        for lab in critical_labs:
            test_name = str(lab.get("test", "")).strip()
            mentions_lab = lab.get("id", "") in sentence or (test_name and test_name.lower() in sentence.lower())
            if mentions_lab and _NEGATION_RE.search(sentence) and not re.search(r"\b(?:critical|abnormal|elevated|high|low)\b", sentence, re.IGNORECASE):
                negation_conflicts.append(f"{lab['id']} ({test_name}): minimizing language in '{sentence.strip()}'")

    return invalid_citations, numeric_drift, negation_conflicts


def validate_guardrails(handoff: str, labs: list[dict], *, required_followups: list[str] | None = None,
                        finalized: bool = False, snapshot: dict | None = None) -> GuardrailResult:
    """Validate text against the original lab records and optional snapshot, not model-generated items."""
    alerts = [lab['alert_text'] for lab in labs
              if str(lab.get('reported_flag', '')).lower() == 'critical' and lab.get('alert_text')]
    missing = [alert for alert in alerts if alert not in handoff]
    _, separator, followup_section = handoff.partition("\nItems for follow-up\n")
    present_followups = set(followup_section.splitlines()) if separator else set()
    missing_followups = [line for line in (required_followups or []) if line not in present_followups]
    matches = [m.group(0) for m in _ADVICE.finditer(handoff)]
    content_ok = bool(handoff.strip().removeprefix(DRAFT_HEADER).strip())
    header_ok = finalized or handoff.startswith(DRAFT_HEADER)

    invalid_citations: list[str] = []
    numeric_drift: list[str] = []
    negation_conflicts: list[str] = []
    if snapshot is not None:
        invalid_citations, numeric_drift, negation_conflicts = _check_citations_and_drift(handoff, snapshot)

    citations_ok = not invalid_citations
    numeric_ok = not numeric_drift
    negation_ok = not negation_conflicts

    return GuardrailResult(
        passed=content_ok and header_ok and not missing and not missing_followups and not matches
        and citations_ok and numeric_ok and negation_ok,
        content_present_passed=content_ok, draft_header_passed=header_ok, alert_preservation_passed=not missing,
        followup_preservation_passed=not missing_followups,
        medication_advice_passed=not matches,
        citation_integrity_passed=citations_ok,
        numeric_drift_passed=numeric_ok,
        negation_conflict_passed=negation_ok,
        missing_alerts=missing, missing_followups=missing_followups,
        medication_advice_matches=matches,
        invalid_citations=invalid_citations,
        numeric_drift_issues=numeric_drift,
        negation_conflicts=negation_conflicts,
    )
