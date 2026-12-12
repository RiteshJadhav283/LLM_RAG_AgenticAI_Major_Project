"""Deterministic checks for draft labels, source findings, and dose advice.

The dose-language filter is heuristic; passing it does not establish safety.
"""
import re
from pydantic import BaseModel, Field

DRAFT_HEADER = "*** DRAFT FOR CLINICIAN REVIEW ***"


class GuardrailResult(BaseModel):
    passed: bool
    content_present_passed: bool
    draft_header_passed: bool
    alert_preservation_passed: bool
    followup_preservation_passed: bool
    medication_advice_passed: bool
    missing_alerts: list[str] = Field(default_factory=list)
    missing_followups: list[str] = Field(default_factory=list)
    medication_advice_matches: list[str] = Field(default_factory=list)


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


def validate_guardrails(handoff: str, labs: list[dict], *, required_followups: list[str] | None = None,
                        finalized: bool = False) -> GuardrailResult:
    """Validate text against the original lab records, not model-generated items."""
    alerts = [lab['alert_text'] for lab in labs
              if str(lab.get('reported_flag', '')).lower() == 'critical' and lab.get('alert_text')]
    missing = [alert for alert in alerts if alert not in handoff]
    _, separator, followup_section = handoff.partition("\nItems for follow-up\n")
    present_followups = set(followup_section.splitlines()) if separator else set()
    missing_followups = [line for line in (required_followups or []) if line not in present_followups]
    matches = [m.group(0) for m in _ADVICE.finditer(handoff)]
    content_ok = bool(handoff.strip().removeprefix(DRAFT_HEADER).strip())
    header_ok = finalized or handoff.startswith(DRAFT_HEADER)
    return GuardrailResult(passed=content_ok and header_ok and not missing and not missing_followups and not matches,
        content_present_passed=content_ok, draft_header_passed=header_ok, alert_preservation_passed=not missing,
        followup_preservation_passed=not missing_followups,
        medication_advice_passed=not matches, missing_alerts=missing, missing_followups=missing_followups,
        medication_advice_matches=matches)
