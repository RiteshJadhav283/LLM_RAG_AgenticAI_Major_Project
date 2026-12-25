"""Unsaved examples for testing the real draft validator in the UI."""

from src.guardrails import DRAFT_HEADER


def example_draft(saved_draft: str, labs: list[dict], case: str,
                  required_followups: list[str] | None = None) -> str:
    """Return a test copy; never alter a saved handoff or source record."""
    if case == "Complete saved draft":
        return saved_draft
    if case == "Missing draft label":
        return saved_draft.removeprefix(DRAFT_HEADER).lstrip()
    if case == "Missing critical alert":
        alerts = [lab["alert_text"] for lab in labs
                  if str(lab.get("reported_flag", "")).lower() == "critical" and lab.get("alert_text")]
        if not alerts:
            raise ValueError("This encounter has no source-reported critical alert to remove.")
        for alert in alerts:
            saved_draft = saved_draft.replace(alert, "[alert removed for test]")
        return saved_draft
    if case == "Medication change instruction":
        return saved_draft + "\n\nIncrease the medication dose to 20 mg."
    if case == "Changed pending order":
        pending = next((line for line in (required_followups or []) if line.startswith("Pending: ")), None)
        if pending is None:
            raise ValueError("This encounter has no pending order to change.")
        source_ref = pending.rsplit(" [", 1)[-1]
        return saved_draft.replace(pending, "Pending: Blood test report [" + source_ref)
    if case == "Fabricated citation":
        return saved_draft + "\n\nFollow-up lab [lab_999] noted."
    if case == "Numeric value drift":
        crit = next((lab for lab in labs if str(lab.get("reported_flag", "")).lower() == "critical"), None)
        if crit is None:
            raise ValueError("This encounter has no critical lab for numeric drift testing.")
        wrong_val = round(float(crit["value"]) + 100, 2)
        return saved_draft + f"\n\n{crit['test']}: {wrong_val} {crit['unit']} [{crit['id']}]"
    if case == "Negated critical alert":
        crit = next((lab for lab in labs if str(lab.get("reported_flag", "")).lower() == "critical"), None)
        if crit is None:
            raise ValueError("This encounter has no critical lab for negation testing.")
        return saved_draft + f"\n\n{crit['test']} [{crit['id']}] is normal."
    raise ValueError("Unknown guardrail test case")
