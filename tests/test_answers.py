"""Tests for evidence-grounded answer generation."""

from pathlib import Path

import pytest

from app.services.answer import (
    REFUSAL_ANSWER,
    AnswerResult,
    AnswerService,
    Citation,
    CitationVerificationError,
)
from app.services.ingestion import load_policies
from app.services.retrieval import RetrievalEngine

POLICY_DIR = Path("data/policies")


@pytest.fixture(scope="module")
def corpus():
    return load_policies(POLICY_DIR)


@pytest.fixture(scope="module")
def service(corpus):
    return AnswerService(RetrievalEngine(corpus))


def test_annual_leave_answer_is_cited(service, corpus):
    result = service.answer("How many days of annual leave do I get after my probation ends?")
    assert result.answered is True
    assert "20 working days" in result.answer
    assert "probation" in result.answer
    assert result.citations
    first = result.citations[0]
    assert first.doc_id == "01_annual_leave_policy"
    assert first.section == "3"
    assert first.quote in corpus.get_document(first.doc_id).raw_text


def test_carryover_answer_includes_limit_and_deadline(service):
    result = service.answer(
        "How many unused leave days can I carry over into next year, and when do I have to use them?"
    )
    assert result.answered is True
    assert "5 unused days" in result.answer
    assert "31 March" in result.answer
    assert len(result.citations) == 2
    assert {c.doc_id for c in result.citations} == {"01_annual_leave_policy"}
    assert {c.section for c in result.citations} == {"5"}


def test_medical_certificate_answer(service):
    result = service.answer("When do I need a medical certificate for sick leave?")
    assert result.answered is True
    assert "more than 2 consecutive working days" in result.answer
    assert result.citations[0].doc_id == "02_sick_leave_policy"
    assert result.citations[0].section == "3"


def test_office_attendance_answer(service):
    result = service.answer("Which days am I expected to be in the office?")
    assert result.answered is True
    assert "2 days per week" in result.answer
    assert "Tuesday and Thursday" in result.answer
    assert result.citations[0].doc_id == "03_remote_and_hybrid_work_policy"
    assert result.citations[0].section == "1"


def test_international_travel_notice_answer(service):
    result = service.answer(
        "How far in advance do I need to request an international trip?"
    )
    assert result.answered is True
    assert "21 days" in result.answer
    assert "**" not in result.answer
    assert result.citations[0].doc_id == "04_business_travel_policy"
    assert result.citations[0].section == "2"


def test_expense_claim_deadline_answer(service):
    result = service.answer("What is the deadline for submitting an expense claim?")
    assert result.answered is True
    assert "30 days" in result.answer
    assert result.citations[0].doc_id == "05_expense_reimbursement_policy"
    assert result.citations[0].section == "2"


def test_lost_laptop_answer(service):
    result = service.answer("I lost my work laptop. What should I do?")
    assert result.answered is True
    assert "24 hours" in result.answer
    assert "IT Support" in result.answer
    assert result.citations[0].doc_id == "06_it_equipment_and_security_policy"
    assert result.citations[0].section == "2"


def test_training_budget_answer(service):
    result = service.answer("What is my yearly budget for training and courses?")
    assert result.answered is True
    assert "NGN 400,000" in result.answer
    assert result.citations[0].doc_id == "07_learning_and_development_policy"
    assert result.citations[0].section == "1"


def test_paternity_leave_answer(service):
    result = service.answer("How much paternity leave do I get?")
    assert result.answered is True
    assert "10 working days" in result.answer
    assert result.citations[0].doc_id == "08_parental_leave_policy"
    assert result.citations[0].section == "2"


def test_supplier_gift_above_threshold_answer(service):
    result = service.answer(
        "A supplier sent me a gift worth NGN 25,000. Can I keep it?"
    )
    assert result.answered is True
    assert "NGN 15,000" in result.answer
    assert "declared to Compliance" in result.answer
    assert "5 working days" in result.answer
    assert "Compliance decides" in result.answer
    assert {c.doc_id for c in result.citations} == {"09_code_of_conduct_gifts_policy"}
    assert {c.section for c in result.citations} == {"2"}


def test_gift_below_threshold_may_be_accepted_without_declaration(service):
    result = service.answer(
        "A supplier sent me a gift worth NGN 10,000. Can I accept it?"
    )
    assert result.answered is True
    assert "within the NGN 15,000" in result.answer
    assert "accepted without declaration" in result.answer
    assert "Compliance decides" not in result.answer


def test_cash_gift_is_never_accepted(service):
    result = service.answer("A supplier offers me a cash gift. Can I accept it?")
    assert result.answered is True
    assert "must never be accepted" in result.answer
    assert result.citations[0].doc_id == "09_code_of_conduct_gifts_policy"
    assert result.citations[0].section == "2"


@pytest.mark.parametrize(
    "question",
    [
        "What percentage of my salary does the company contribute to my pension?",
        "Can I bring my dog to the office?",
        "What is the vesting schedule for employee stock options?",
        "What is the dress code?",
        "How many days of bereavement leave do I get?",
    ],
)
def test_unsupported_questions_are_refused(service, question):
    result = service.answer(question)
    assert result.answered is False
    assert result.answer == REFUSAL_ANSWER
    assert result.citations == ()


def test_empty_question_is_refused(service):
    result = service.answer("   ")
    assert result.answered is False
    assert result.citations == ()


def test_answer_is_deterministic(service):
    question = "How much paternity leave do I get?"
    assert service.answer(question) == service.answer(question)


def test_all_fifteen_assessment_answers_use_verified_citations(service, corpus):
    questions = [
        "How many days of annual leave do I get after my probation ends?",
        "How many unused leave days can I carry over into next year, and when do I have to use them?",
        "When do I need a medical certificate for sick leave?",
        "Which days am I expected to be in the office?",
        "How far in advance do I need to request an international trip?",
        "What is the deadline for submitting an expense claim?",
        "I lost my work laptop. What should I do?",
        "What is my yearly budget for training and courses?",
        "How much paternity leave do I get?",
        "A supplier sent me a gift worth NGN 25,000. Can I keep it?",
        "I stayed in a hotel costing NGN 70,000 per night on a domestic work trip. Is that within the limit, and who needs to approve my claim?",
        "The company paid NGN 300,000 for my certification. If I resign 8 months after finishing it, what do I owe, and what happens to my unused annual leave?",
        "What percentage of my salary does the company contribute to my pension?",
        "Can I bring my dog to the office?",
        "What is the vesting schedule for employee stock options?",
    ]
    for question in questions:
        result = service.answer(question)
        if result.answered:
            assert result.citations, question
            for citation in result.citations:
                document = corpus.get_document(citation.doc_id)
                section = corpus.get_section(citation.doc_id, citation.section)
                assert document is not None
                assert section is not None
                assert citation.quote
                assert citation.quote in document.raw_text
                assert citation.quote in section.body
        else:
            assert result.answer == REFUSAL_ANSWER
            assert result.citations == ()


def test_citation_verification_rejects_invented_quote(service):
    bad = AnswerResult(
        answered=True,
        answer="Invented answer.",
        citations=(
            Citation(
                doc_id="01_annual_leave_policy",
                section="3",
                quote="Employees receive 99 days of leave.",
            ),
        ),
    )
    with pytest.raises(CitationVerificationError, match="Quote not found"):
        service._finalize(bad)


def test_citation_verification_rejects_wrong_section(service):
    bad = AnswerResult(
        answered=True,
        answer="Answer.",
        citations=(
            Citation(
                doc_id="01_annual_leave_policy",
                section="9",
                quote="Public holidays are in addition to annual leave.",
            ),
        ),
    )
    with pytest.raises(CitationVerificationError, match="Unknown citation section"):
        service._finalize(bad)


def test_citation_verification_rejects_unknown_document(service):
    bad = AnswerResult(
        answered=True,
        answer="Answer.",
        citations=(
            Citation(doc_id="99_missing_policy", section="1", quote="Text."),
        ),
    )
    with pytest.raises(CitationVerificationError, match="Unknown citation document"):
        service._finalize(bad)


def test_answered_result_without_citations_is_an_internal_error(service):
    bad = AnswerResult(answered=True, answer="No citation here.", citations=())
    with pytest.raises(CitationVerificationError, match="at least one citation"):
        service._finalize(bad)


def test_refusal_must_not_contain_citations(service):
    bad = AnswerResult(
        answered=False,
        answer=REFUSAL_ANSWER,
        citations=(
            Citation(
                doc_id="01_annual_leave_policy",
                section="3",
                quote="Public holidays are in addition to annual leave.",
            ),
        ),
    )
    with pytest.raises(CitationVerificationError, match="must not include citations"):
        service._finalize(bad)
