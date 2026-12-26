"""Tests for the policy retrieval engine."""

from pathlib import Path

import pytest

from app.services.ingestion import load_policies
from app.services.retrieval import RetrievalEngine

POLICY_DIR = Path("data/policies")


@pytest.fixture(scope="module")
def engine():
    return RetrievalEngine(load_policies(POLICY_DIR))


@pytest.mark.parametrize(
    ("question", "doc_id", "section"),
    [
        ("How many days of annual leave do I get?", "01_annual_leave_policy", "3"),
        (
            "Can I carry over unused annual leave to next year?",
            "01_annual_leave_policy",
            "5",
        ),
        (
            "When do I need a medical certificate?",
            "02_sick_leave_policy",
            "3",
        ),
        (
            "How many days per week must I work from the office?",
            "03_remote_and_hybrid_work_policy",
            "1",
        ),
        (
            "How much notice is needed for international travel?",
            "04_business_travel_policy",
            "2",
        ),
        (
            "What is the deadline to submit an expense claim?",
            "05_expense_reimbursement_policy",
            "2",
        ),
        (
            "My company laptop was stolen. What should I do?",
            "06_it_equipment_and_security_policy",
            "2",
        ),
        (
            "How much is the yearly training budget?",
            "07_learning_and_development_policy",
            "1",
        ),
        (
            "How many days of paternity leave do fathers get?",
            "08_parental_leave_policy",
            "2",
        ),
        (
            "Can I accept a gift from a supplier worth NGN 20,000?",
            "09_code_of_conduct_gifts_policy",
            "2",
        ),
    ],
)
def test_top_hit_is_the_expected_policy_section(engine, question, doc_id, section):
    result = engine.search(question)
    assert result.supported is True
    assert result.hits
    assert result.hits[0].doc_id == doc_id
    assert result.hits[0].section_number == section


def test_paraphrase_with_synonyms_finds_carryover_section(engine):
    result = engine.search("How much vacation can I roll over?")
    assert result.supported is True
    assert result.hits[0].doc_id == "01_annual_leave_policy"
    assert result.hits[0].section_number == "5"


def test_paraphrase_finds_lost_device_rules(engine):
    result = engine.search("I lost my work computer. What do I do?")
    assert result.supported is True
    assert result.hits[0].doc_id == "06_it_equipment_and_security_policy"
    assert result.hits[0].section_number == "2"


@pytest.mark.parametrize(
    "question",
    [
        "What percentage of my salary does the company contribute to my pension?",
        "Can I bring my dog to the office?",
        "How long until my employee stock options vest?",
        "What is the dress code?",
        "How many days of bereavement leave do I get?",
    ],
)
def test_unsupported_questions_are_not_supported(engine, question):
    result = engine.search(question)
    assert result.supported is False
    assert result.coverage < engine.min_coverage


def test_hotel_question_retrieves_accommodation_and_approval_policies(engine):
    question = (
        "A domestic hotel costs NGN 70,000 per night. Is it within the "
        "accommodation limit, and who must approve the expense claim?"
    )
    result = engine.search(question)
    assert result.supported is True
    pairs = {(hit.doc_id, hit.section_number) for hit in result.hits}
    assert ("04_business_travel_policy", "4") in pairs
    assert ("05_expense_reimbursement_policy", "3") in pairs


def test_repayment_question_retrieves_learning_and_leave_policies(engine):
    question = (
        "A company-funded certification cost NGN 300,000 and I resigned 8 months "
        "after completing it. Calculate the repayment and explain the treatment "
        "of unused annual leave."
    )
    result = engine.search(question)
    assert result.supported is True
    pairs = {(hit.doc_id, hit.section_number) for hit in result.hits}
    assert ("07_learning_and_development_policy", "4") in pairs
    assert ("01_annual_leave_policy", "6") in pairs


def test_hits_are_ranked_by_descending_score(engine):
    result = engine.search("How many days of paternity leave do fathers get?")
    scores = [hit.score for hit in result.hits]
    assert scores == sorted(scores, reverse=True)
    assert scores[0] > scores[-1]


def test_hits_include_doc_id_section_and_matched_terms(engine):
    result = engine.search("How many days of paternity leave do fathers get?")
    top = result.hits[0]
    assert top.doc_id == "08_parental_leave_policy"
    assert top.section_number == "2"
    assert top.matched_terms
    assert "paternity" in top.matched_terms


def test_empty_and_stopword_only_questions_return_nothing(engine):
    for question in ("", "   ", "how do I?", "the and of"):
        result = engine.search(question)
        assert result.supported is False
        assert result.hits == ()
        assert result.coverage == 0.0


def test_search_is_deterministic(engine):
    first = engine.search("What is the sick leave entitlement?")
    second = engine.search("What is the sick leave entitlement?")
    assert first == second


def test_top_k_limit_is_respected(engine):
    result = engine.search("leave policy days", top_k=2)
    assert len(result.hits) <= 2


def test_query_terms_remove_question_filler(engine):
    terms = engine.query_terms("How many days of annual leave do I get?")
    assert terms == ("days", "annual", "leave")
