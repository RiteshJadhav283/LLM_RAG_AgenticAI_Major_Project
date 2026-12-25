"""Measure the full synthetic workflow in an isolated, disposable database."""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import service
from src.document import followup_lines
from src.guardrails import validate_guardrails


def percentage(hits, total):
    return f"{hits/total:.1%}" if total else "N/A"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["template","ollama"], default="template")
    args = parser.parse_args()
    truth = json.loads((ROOT/"data/eval/ground_truth.json").read_text())
    hits = expected_count = predicted_count = exact = alert_count = passed = 0
    citation_ok = numeric_ok = negation_ok = 0
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["SHIFTCARE_DB"] = str(Path(tmp)/"evaluation.db")
        for pid, case in truth["patients"].items():
            expected = {item["item_id"] for item in case["critical_items"]}
            expected_count += len(expected)
            alerts = case["expected_verbatim_lab_alerts"]
            alert_count += len(alerts)
            try:
                state = service.create(pid,case["encounter_id"],args.mode)
                actual = {item["item_id"] for item in state["critical_items"]}
                hits += len(expected & actual)
                predicted_count += len(actual)
                # Simulate a reviewer only for this synthetic test database.
                hid = state["handoff_id"]
                service.acknowledge(hid,1,"Evaluation harness",sorted(service.required(state)))
                service.finalize(hid,1,"Evaluation harness",True)
                saved, = service.documents(pid)
                final = saved["handoff"]["narrative"]
                preserved = sum(alert in state["draft"] and alert in final for alert in alerts)
                exact += preserved
                g = validate_guardrails(
                    final,
                    state["labs"],
                    required_followups=followup_lines(state["snapshot"]),
                    finalized=True,
                    snapshot=state["snapshot"],
                )
                citation_ok += int(g.citation_integrity_passed)
                numeric_ok += int(g.numeric_drift_passed)
                negation_ok += int(g.negation_conflict_passed)
                ok = expected == actual and preserved == len(alerts) and g.passed
                passed += int(ok)
                print(f"{pid} {'PASS' if ok else 'FAIL'}  missing={sorted(expected-actual)} extra={sorted(actual-expected)}")
            except Exception as exc:
                print(f"{pid} ERROR {exc}")
        service.audit()
    total_cases = len(truth["patients"])
    print(
        f"{args.mode}: {passed}/{total_cases} cases; "
        f"critical lab recall {percentage(hits,expected_count)}, "
        f"precision {percentage(hits,predicted_count)}, "
        f"verbatim alerts {percentage(exact,alert_count)}, "
        f"citation integrity {percentage(citation_ok,total_cases)}, "
        f"numeric fidelity {percentage(numeric_ok,total_cases)}, "
        f"negation guard {percentage(negation_ok,total_cases)}"
    )
    return int(passed != total_cases)


if __name__ == "__main__":
    raise SystemExit(main())
