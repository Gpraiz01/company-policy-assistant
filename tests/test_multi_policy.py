"""Tests for questions that need evidence from more than one policy."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.answer import AnswerService
from app.services.ingestion import load_policies
from app.services.retrieval import RetrievalEngine

POLICY_DIR = Path("data/policies")

Q11 = (
    "I stayed in a hotel costing NGN 70,000 per night on a domestic work trip. "
    "Is that within the limit, and who needs to approve my claim?"
)
Q12 = (
    "The company paid NGN 300,000 for my certification. If I resign 8 months "
    "after finishing it, what do I owe, and what happens to my unused annual leave?"
)


@pytest.fixture(scope="module")
def corpus():
    return load_policies(POLICY_DIR)


@pytest.fixture(scope="module")
def service(corpus):
    return AnswerService(RetrievalEngine(corpus), corpus)


def citation_pairs(result):
    return {(citation.doc_id, citation.section) for citation in result.citations}


def test_q11_hotel_is_within_domestic_limit_with_manager_and_finance_approval(
    service, corpus
):
    result = service.answer(Q11)
    assert result.answered is True
    assert "NGN 70,000" in result.answer
    assert "within" in result.answer
    assert "NGN 80,000" in result.answer
    assert "above NGN 50,000" in result.answer
    assert "line manager and Finance approval" in result.answer
    assert citation_pairs(result) == {
        ("04_business_travel_policy", "4"),
        ("05_expense_reimbursement_policy", "3"),
    }
    for citation in result.citations:
        document = corpus.get_document(citation.doc_id)
        section = corpus.get_section(citation.doc_id, citation.section)
        assert citation.quote in document.raw_text
        assert citation.quote in section.body


def test_q11_hotel_above_domestic_limit_is_reported_as_above_limit(service):
    question = (
        "A domestic hotel costs NGN 90,000 per night. Is it within the limit, "
        "and who must approve my expense claim?"
    )
    result = service.answer(question)
    assert result.answered is True
    assert "above the maximum domestic hotel rate of NGN 80,000 per night" in result.answer
    assert "line manager and Finance approval" in result.answer
    assert ("04_business_travel_policy", "4") in citation_pairs(result)
    assert ("05_expense_reimbursement_policy", "3") in citation_pairs(result)


def test_q11_hotel_below_approval_threshold_needs_only_line_manager(service):
    question = (
        "A domestic hotel costs NGN 40,000 per night. Is it within the limit, "
        "and who must approve my expense claim?"
    )
    result = service.answer(question)
    assert result.answered is True
    assert "within the maximum domestic hotel rate of NGN 80,000 per night" in result.answer
    assert "up to NGN 50,000" in result.answer
    assert "line manager approval" in result.answer
    assert "Finance approval" not in result.answer
    assert ("05_expense_reimbursement_policy", "3") in citation_pairs(result)


def test_q11_does_not_use_approval_rule_for_the_wrong_currency(service):
    question = (
        "An international hotel costs USD 150 per night. Is it within the limit, "
        "and who must approve my expense claim?"
    )
    result = service.answer(question)
    # The policy gives USD hotel limits but NGN approval thresholds, so the
    # assistant must not invent a currency conversion.
    assert result.answered is True
    assert "USD 180" in result.answer
    assert "line manager and Finance approval" not in result.answer


def test_q12_repayment_and_unused_leave_answer(service, corpus):
    result = service.answer(Q12)
    assert result.answered is True
    assert "more than NGN 200,000" in result.answer
    assert "within 12 months" in result.answer
    assert "50% of the cost must be repaid: NGN 150,000" in result.answer
    assert "deducted from the final salary where possible" in result.answer
    assert "paid out at the employee's basic daily rate" in result.answer
    assert "Leave taken in excess of the accrued amount is deducted" in result.answer
    assert citation_pairs(result) == {
        ("07_learning_and_development_policy", "4"),
        ("01_annual_leave_policy", "6"),
    }
    assert len(result.citations) == 4
    for citation in result.citations:
        document = corpus.get_document(citation.doc_id)
        section = corpus.get_section(citation.doc_id, citation.section)
        assert citation.quote in document.raw_text
        assert citation.quote in section.body


def test_q12_resignation_after_twelve_months_means_no_repayment(service):
    question = (
        "The company paid NGN 300,000 for my certification. If I resign 14 months "
        "after finishing it, what do I owe?"
    )
    result = service.answer(question)
    assert result.answered is True
    assert "No repayment is required" in result.answer
    assert "more than 12 months" in result.answer
    assert ("07_learning_and_development_policy", "4") in citation_pairs(result)


def test_q12_cost_at_threshold_means_no_repayment(service):
    question = (
        "The company paid NGN 200,000 for my certification. If I resign 3 months "
        "after finishing it, what do I owe?"
    )
    result = service.answer(question)
    assert result.answered is True
    assert "No repayment is required" in result.answer
    assert "not more than NGN 200,000" in result.answer


def test_q12_resignation_exactly_at_twelve_months_requires_repayment(service):
    question = (
        "The company paid NGN 300,000 for my certification. If I resign 12 months "
        "after finishing it, what do I owe?"
    )
    result = service.answer(question)
    assert result.answered is True
    assert "NGN 150,000" in result.answer
    assert "No repayment" not in result.answer


def test_q12_non_round_repayment_is_calculated_correctly(service):
    question = (
        "The company paid NGN 250,000 for my certification. If I resign 6 months "
        "after finishing it, what do I owe?"
    )
    result = service.answer(question)
    assert result.answered is True
    assert "NGN 125,000" in result.answer


def test_api_returns_multi_policy_citations_for_q11_and_q12(service):
    with TestClient(create_app(service), raise_server_exceptions=False) as client:
        for question, expected_docs in (
            (Q11, {"04_business_travel_policy", "05_expense_reimbursement_policy"}),
            (Q12, {"07_learning_and_development_policy", "01_annual_leave_policy"}),
        ):
            response = client.post("/ask", json={"question": question})
            assert response.status_code == 200
            body = response.json()
            assert body["answered"] is True
            assert {c["doc_id"] for c in body["citations"]} == expected_docs
