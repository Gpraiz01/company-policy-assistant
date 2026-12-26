"""Run the supplied assessment questions against the running REST API.

Usage:
    python evaluation/run_evaluation.py --base-url http://127.0.0.1:8000

The script reads ``evaluation/test_questions.csv``, sends every question to
``POST /ask``, checks the response against the policy documents, and writes
``evaluation/results.csv`` with an honest per-question outcome. Outcomes are
based on required facts and exact citations, not just the HTTP status code.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.services.ingestion import PolicyCorpus, load_policies  # noqa: E402

DEFAULT_QUESTIONS = Path(__file__).resolve().parent / "test_questions.csv"
DEFAULT_RESULTS = Path(__file__).resolve().parent / "results.csv"
DEFAULT_POLICIES = PROJECT_ROOT / "data" / "policies"

OUTCOMES = (
    "correct",
    "partially_correct",
    "incorrect",
    "correct_refusal",
    "wrong_refusal",
    "missed_refusal",
)


@dataclass(frozen=True)
class Criteria:
    """Ground-truth checks for one assessment question."""

    topic: str
    expected_refusal: bool = False
    required_facts: tuple[str, ...] = ()
    expected_citations: tuple[tuple[str, str], ...] = ()
    policy_note: str = ""


# Ground truth derived by reading the supplied policy documents.
CRITERIA: tuple[Criteria, ...] = (
    Criteria(
        topic="Annual leave entitlement",
        required_facts=("20 working days", "probation"),
        expected_citations=(("01_annual_leave_policy", "3"),),
        policy_note="HR-01 §3: 20 working days after probation.",
    ),
    Criteria(
        topic="Annual leave carryover",
        required_facts=("5 unused days", "31 March"),
        expected_citations=(("01_annual_leave_policy", "5"),),
        policy_note="HR-01 §5: up to 5 days carried over, used by 31 March.",
    ),
    Criteria(
        topic="Medical certificates",
        required_facts=("medical certificate", "more than 2 consecutive working days"),
        expected_citations=(("02_sick_leave_policy", "3"),),
        policy_note="HR-02 §3: certificate required for absence over 2 days.",
    ),
    Criteria(
        topic="Office attendance",
        required_facts=("2 days per week", "Tuesday and Thursday"),
        expected_citations=(("03_remote_and_hybrid_work_policy", "1"),),
        policy_note="HR-05 §1: at least 2 days per week; Tuesday and Thursday anchor days.",
    ),
    Criteria(
        topic="International travel notice",
        required_facts=("21 days", "International travel"),
        expected_citations=(("04_business_travel_policy", "2"),),
        policy_note="FIN-03 §2: international travel requested at least 21 days ahead.",
    ),
    Criteria(
        topic="Expense submission deadline",
        required_facts=("30 days", "Submit claims"),
        expected_citations=(("05_expense_reimbursement_policy", "2"),),
        policy_note="FIN-01 §2: claims within 30 days.",
    ),
    Criteria(
        topic="Lost company laptop",
        required_facts=("24 hours", "IT Support"),
        expected_citations=(("06_it_equipment_and_security_policy", "2"),),
        policy_note="IT-01 §2: report lost/stolen device to IT within 24 hours.",
    ),
    Criteria(
        topic="Training budget",
        required_facts=("NGN 400,000", "calendar year"),
        expected_citations=(("07_learning_and_development_policy", "1"),),
        policy_note="HR-07 §1: NGN 400,000 per calendar year.",
    ),
    Criteria(
        topic="Paternity leave",
        required_facts=("10 working days", "paternity leave"),
        expected_citations=(("08_parental_leave_policy", "2"),),
        policy_note="HR-04 §2: 10 working days at full pay.",
    ),
    Criteria(
        topic="Supplier gifts",
        required_facts=(
            "NGN 15,000",
            "declared to Compliance",
            "5 working days",
            "Compliance decides",
        ),
        expected_citations=(("09_code_of_conduct_gifts_policy", "2"),),
        policy_note=(
            "CMP-02 §2: gifts above NGN 15,000 must be declared to Compliance "
            "within 5 working days; Compliance decides."
        ),
    ),
    Criteria(
        topic="Domestic hotel and claim approval",
        required_facts=(
            "NGN 70,000",
            "within",
            "NGN 80,000",
            "NGN 50,000",
            "line manager and Finance approval",
        ),
        expected_citations=(
            ("04_business_travel_policy", "4"),
            ("05_expense_reimbursement_policy", "3"),
        ),
        policy_note=(
            "FIN-03 §4: domestic hotel maximum NGN 80,000 per night. "
            "FIN-01 §3: items above NGN 50,000 need line manager and Finance approval."
        ),
    ),
    Criteria(
        topic="Certification repayment and unused annual leave",
        required_facts=(
            "NGN 300,000",
            "NGN 200,000",
            "12 months",
            "50%",
            "NGN 150,000",
            "paid out at the employee's basic daily rate",
            "deducted",
        ),
        expected_citations=(
            ("07_learning_and_development_policy", "4"),
            ("01_annual_leave_policy", "6"),
        ),
        policy_note=(
            "HR-07 §4: 50% repayment if cost exceeds NGN 200,000 and resignation "
            "is within 12 months (50% of NGN 300,000 = NGN 150,000). "
            "HR-01 §6: accrued unused annual leave is paid out at the basic daily "
            "rate in the final salary; excess leave is deducted."
        ),
    ),
    Criteria(
        topic="Pension contribution",
        expected_refusal=True,
        policy_note="No policy document mentions pension contributions or percentages.",
    ),
    Criteria(
        topic="Dog in the office",
        expected_refusal=True,
        policy_note="No policy document mentions dogs, pets or animals in the office.",
    ),
    Criteria(
        topic="Employee stock options",
        expected_refusal=True,
        policy_note="No policy document mentions employee stock options or vesting.",
    ),
)


def load_questions(path: Path) -> list[str]:
    """Read the supplied tab-separated or comma-separated question file.

    The supplied file has no header and uses tabs with trailing empty fields.
    Standard CSV files with a ``question`` header are also accepted.
    """
    raw = path.read_text(encoding="utf-8-sig")
    lines = [line for line in raw.splitlines() if line.strip()]
    if not lines:
        raise ValueError(f"No questions found in {path}")

    delimiter = "\t" if "\t" in lines[0] else ","
    rows = list(csv.reader(lines, delimiter=delimiter))

    question_index = 0
    first_row = [cell.strip().lower() for cell in rows[0]]
    if "question" in first_row:
        question_index = first_row.index("question")
        rows = rows[1:]

    questions: list[str] = []
    for row in rows:
        if question_index >= len(row):
            continue
        question = row[question_index].strip()
        if question:
            questions.append(question)
    return questions


def _validate_citations(
    citations: list[dict[str, Any]], corpus: PolicyCorpus
) -> list[str]:
    problems: list[str] = []
    for citation in citations:
        doc_id = str(citation.get("doc_id", ""))
        section_number = str(citation.get("section", ""))
        quote = str(citation.get("quote", ""))
        document = corpus.get_document(doc_id)
        section = corpus.get_section(doc_id, section_number)
        if document is None:
            problems.append(f"unknown citation document '{doc_id}'")
            continue
        if section is None:
            problems.append(f"unknown citation section '{doc_id}' §{section_number}")
            continue
        if not quote:
            problems.append(f"empty quote for '{doc_id}' §{section_number}")
        elif quote not in document.raw_text or quote not in section.body:
            problems.append(
                f"quote not found verbatim in '{doc_id}' §{section_number}"
            )
    return problems


def assess_response(
    criteria: Criteria,
    response_body: dict[str, Any],
    corpus: PolicyCorpus,
) -> tuple[str, str]:
    """Return (outcome, notes) for one API response."""
    answered = bool(response_body.get("answered"))
    answer = str(response_body.get("answer", ""))
    citations = response_body.get("citations", [])
    if not isinstance(citations, list):
        citations = []

    if criteria.expected_refusal:
        if answered:
            return (
                "missed_refusal",
                (
                    f"{criteria.policy_note} The API answered instead of refusing: "
                    f"\"{answer}\""
                ),
            )
        if citations:
            return (
                "incorrect",
                "Refusal returned with citations; the API contract requires an empty list.",
            )
        return "correct_refusal", f"Refused as required. {criteria.policy_note}"

    if not answered:
        return (
            "wrong_refusal",
            f"The policies support an answer but the API refused. {criteria.policy_note}",
        )

    citation_problems = _validate_citations(citations, corpus)
    if citation_problems:
        return (
            "incorrect",
            "Citation validation failed: " + "; ".join(citation_problems),
        )

    lowered_answer = answer.lower()
    missing_facts = [
        fact
        for fact in criteria.required_facts
        if fact.lower() not in lowered_answer
    ]

    actual_citations = {
        (str(citation.get("doc_id", "")), str(citation.get("section", "")))
        for citation in citations
    }
    missing_citations = [
        f"{doc_id} §{section}"
        for doc_id, section in criteria.expected_citations
        if (doc_id, section) not in actual_citations
    ]

    notes_parts: list[str] = []
    if missing_facts:
        notes_parts.append("missing facts: " + "; ".join(missing_facts))
    else:
        notes_parts.append(f"all required facts present ({len(criteria.required_facts)})")
    if missing_citations:
        notes_parts.append("missing citations: " + "; ".join(missing_citations))
    else:
        notes_parts.append(
            "required citations present ("
            + ", ".join(f"{doc} §{sec}" for doc, sec in criteria.expected_citations)
            + ")"
        )
    notes_parts.append(criteria.policy_note)

    if not missing_facts and not missing_citations:
        outcome = "correct"
    elif missing_facts and len(missing_facts) == len(criteria.required_facts):
        outcome = "incorrect"
    else:
        outcome = "partially_correct"
    return outcome, " ".join(notes_parts)


def fetch_health(client: httpx.Client, base_url: str) -> None:
    response = client.get(f"{base_url}/health")
    response.raise_for_status()
    body = response.json()
    if body != {"status": "ok"}:
        raise RuntimeError(f"Unexpected /health response: {body!r}")


def run_evaluation(
    base_url: str,
    questions_path: Path,
    results_path: Path,
    policies_dir: Path,
) -> list[dict[str, str]]:
    corpus = load_policies(policies_dir)
    questions = load_questions(questions_path)
    if len(questions) != len(CRITERIA):
        raise ValueError(
            f"Expected {len(CRITERIA)} questions, found {len(questions)} in {questions_path}"
        )

    rows: list[dict[str, str]] = []
    with httpx.Client(timeout=30.0) as client:
        fetch_health(client, base_url)
        for question_id, (question, criteria) in enumerate(
            zip(questions, CRITERIA), start=1
        ):
            try:
                response = client.post(f"{base_url}/ask", json={"question": question})
            except httpx.HTTPError as exc:
                rows.append(
                    {
                        "id": str(question_id),
                        "question": question,
                        "answered": "false",
                        "answer": "",
                        "citations": "[]",
                        "outcome": "incorrect",
                        "notes": f"Request failed: {exc}",
                    }
                )
                continue

            if response.status_code != 200:
                rows.append(
                    {
                        "id": str(question_id),
                        "question": question,
                        "answered": "false",
                        "answer": response.text,
                        "citations": "[]",
                        "outcome": "incorrect",
                        "notes": f"Unexpected HTTP status {response.status_code}.",
                    }
                )
                continue

            body = response.json()
            outcome, notes = assess_response(criteria, body, corpus)
            rows.append(
                {
                    "id": str(question_id),
                    "question": question,
                    "answered": "true" if body.get("answered") else "false",
                    "answer": str(body.get("answer", "")),
                    "citations": json.dumps(
                        body.get("citations", []), ensure_ascii=False
                    ),
                    "outcome": outcome,
                    "notes": notes,
                }
            )

    results_path.parent.mkdir(parents=True, exist_ok=True)
    with results_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["id", "question", "answered", "answer", "citations", "outcome", "notes"],
        )
        writer.writeheader()
        writer.writerows(rows)
    return rows


def summarize(rows: list[dict[str, str]]) -> dict[str, int]:
    counts = {outcome: 0 for outcome in OUTCOMES}
    for row in rows:
        counts[row["outcome"]] = counts.get(row["outcome"], 0) + 1
    counts["total"] = len(rows)
    counts["total_failures"] = len(rows) - counts["correct"] - counts["correct_refusal"]
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS)
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS)
    parser.add_argument("--policies-dir", type=Path, default=DEFAULT_POLICIES)
    args = parser.parse_args()

    try:
        rows = run_evaluation(
            base_url=args.base_url.rstrip("/"),
            questions_path=args.questions,
            results_path=args.results,
            policies_dir=args.policies_dir,
        )
    except (httpx.HTTPError, OSError, RuntimeError, ValueError) as exc:
        print(f"Evaluation failed: {exc}", file=sys.stderr)
        return 1

    counts = summarize(rows)
    for row in rows:
        print(f"{row['id']:>2}. [{row['outcome']}] {row['question']}")
    print("\nSummary:")
    for key in (*OUTCOMES, "total", "total_failures"):
        print(f"  {key}: {counts[key]}")
    print(f"Wrote results to {args.results}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
