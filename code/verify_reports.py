"""Recheck all 140 saved questions against the per-report audit indexes."""
import json
from pathlib import Path
import new_question_audit as audit

ROOT = Path(__file__).resolve().parent.parent


def main():
    audit.OUT = ROOT / "output" / "verification_current"
    audit.OUT.mkdir(parents=True, exist_ok=True)
    cases = json.loads((ROOT / "output" / "report_questions" / "questions.json").read_text(encoding="utf-8"))
    audit.save("questions.json", cases)
    results, summaries = audit.run(cases)
    audit.exports(cases, results, summaries, reproduce="python code/verify_reports.py")
    # Publish only complete results to the app after all reports finish.
    audit.OUT = ROOT / "output" / "report_questions"
    audit.save("question_results.json", results)
    audit.save("question_summary.json", summaries)
    audit.exports(cases, results, summaries, reproduce="python code/verify_reports.py")
    print(json.dumps(summaries, indent=2), flush=True)


if __name__ == "__main__":
    main()
