"""Edge-case and negative tests across ingestion, retrieval, answers and API."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.answer import REFUSAL_ANSWER, AnswerService
from app.services.ingestion import load_policies
from app.services.retrieval import RetrievalEngine

POLICY_DIR = Path("data/policies")

ASSESSMENT_QUESTIONS = [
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


@pytest.fixture(scope="module")
def corpus():
    return load_policies(POLICY_DIR)


@pytest.fixture(scope="module")
def engine(corpus):
    return RetrievalEngine(corpus)


@pytest.fixture(scope="module")
def service(engine, corpus):
    return AnswerService(engine, corpus)


@pytest.fixture(scope="module")
def client(service):
    with TestClient(create_app(service), raise_server_exceptions=False) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# Ingestion edge cases
# ---------------------------------------------------------------------------
def test_loader_accepts_utf8_bom_and_crlf_line_endings(tmp_path):
    content = "# BOM Policy\r\n\r\n## 1. First\r\n\r\nLine one.\r\n\r\n## 2. Second\r\n\r\nLine two.\r\n"
    path = tmp_path / "01_bom.md"
    path.write_bytes(b"\xef\xbb\xbf" + content.encode("utf-8"))

    loaded = load_policies(tmp_path)
    document = loaded.get_document("01_bom")
    assert document is not None
    assert document.title == "BOM Policy"
    assert [section.section for section in document.sections] == ["1", "2"]
    assert document.sections[0].body == "Line one."


def test_section_with_empty_body_is_loaded(tmp_path):
    (tmp_path / "01_empty_body.md").write_text(
        "# Policy\n\n## 1. Purpose\n\n## 2. Rules\n\nText.\n", encoding="utf-8"
    )
    loaded = load_policies(tmp_path)
    section = loaded.get_section("01_empty_body", "1")
    assert section is not None
    assert section.heading == "Purpose"
    assert section.body == ""


def test_corpus_lookups_return_none_for_missing_items(corpus):
    assert corpus.get_document("missing") is None
    assert corpus.get_section("01_annual_leave_policy", "99") is None
    assert corpus.get_section("missing", "1") is None


# ---------------------------------------------------------------------------
# Retrieval and answer edge cases
# ---------------------------------------------------------------------------
def test_paraphrase_work_from_home_uses_hybrid_policy(engine, service):
    result = engine.search("Can I work from home?")
    assert result.supported is True
    assert result.hits[0].doc_id == "03_remote_and_hybrid_work_policy"
    assert result.hits[0].section_number == "1"
    answer = service.answer("Can I work from home?")
    assert answer.answered is True
    assert "worked from home" in answer.answer


def test_work_abroad_remotely_requires_approval(service):
    answer = service.answer("Can I work abroad remotely?")
    assert answer.answered is True
    assert "2 weeks" in answer.answer
    assert "outside Nigeria" in answer.answer
    assert "People & Culture" in answer.answer
    assert answer.citations[0].doc_id == "03_remote_and_hybrid_work_policy"
    assert answer.citations[0].section == "2"


def test_core_hours_answer_includes_time_window(service):
    answer = service.answer("What are the core hours?")
    assert answer.answered is True
    assert "10:00 and 16:00" in answer.answer
    assert "core hours" in answer.answer
    assert answer.citations[0].doc_id == "10_working_hours_and_overtime_policy"
    assert answer.citations[0].section == "2"


def test_overtime_answer_distinguishes_grades(service):
    answer = service.answer("When is overtime paid?")
    assert answer.answered is True
    assert "grades 1–4" in answer.answer
    assert "1.5 times" in answer.answer
    assert "grade 5 and above" in answer.answer
    assert answer.citations[0].doc_id == "10_working_hours_and_overtime_policy"
    assert answer.citations[0].section == "3"


def test_toil_question_is_answered_from_overtime_policy(service):
    answer = service.answer("What is the TOIL rule?")
    assert answer.answered is True
    assert "time off in lieu" in answer.answer
    assert "2 months" in answer.answer
    assert answer.citations[0].doc_id == "10_working_hours_and_overtime_policy"
    assert answer.citations[0].section == "3"


def test_password_length_paraphrase_is_answered(service):
    answer = service.answer("What is the minimum password length?")
    assert answer.answered is True
    assert "12 characters" in answer.answer
    assert answer.citations[0].doc_id == "06_it_equipment_and_security_policy"
    assert answer.citations[0].section == "3"


def test_sick_entitlement_chooses_entitlement_section(engine, service):
    result = engine.search("How many sick days do I get?")
    assert result.hits[0].doc_id == "02_sick_leave_policy"
    assert result.hits[0].section_number == "1"
    answer = service.answer("How many sick days do I get?")
    assert "10 paid sick days" in answer.answer
    assert "cannot be carried over or paid out" in answer.answer


@pytest.mark.parametrize(
    ("question", "expected_doc", "expected_section", "expected_text"),
    [
        ("How much is the home working allowance?", "03_remote_and_hybrid_work_policy", "3", "NGN 25,000"),
        ("How many days of study leave do I get?", "07_learning_and_development_policy", "3", "3 paid study days"),
        ("How often are laptops replaced?", "06_it_equipment_and_security_policy", "1", "3 years"),
        ("Can I install my own software on my laptop?", "06_it_equipment_and_security_policy", "5", "Only software approved by IT"),
        ("Are client meals reimbursable?", "05_expense_reimbursement_policy", "5", "NGN 20,000 per person"),
        ("Is alcohol reimbursable on an expense claim?", "05_expense_reimbursement_policy", "5", "Alcohol is not reimbursable"),
        ("What is the payment schedule for expense claims?", "05_expense_reimbursement_policy", "4", "20th"),
        ("How many weeks of maternity leave do I get?", "08_parental_leave_policy", "1", "16 weeks"),
        ("What is the adoption leave entitlement?", "08_parental_leave_policy", "3", "16 weeks"),
        ("How much notice should I give for parental leave?", "08_parental_leave_policy", "4", "8 weeks"),
        ("What is the domestic per diem?", "04_business_travel_policy", "5", "NGN 30,000 per day"),
        ("Can I accept hospitality from a supplier during a tender?", "09_code_of_conduct_gifts_policy", "3", "must be refused"),
        ("How many unused sick days can I carry over?", "02_sick_leave_policy", "1", "cannot be carried over"),
    ],
)
def test_additional_supported_questions(
    service, question, expected_doc, expected_section, expected_text
):
    answer = service.answer(question)
    assert answer.answered is True
    assert expected_text in answer.answer
    assert answer.citations[0].doc_id == expected_doc
    assert answer.citations[0].section == expected_section


@pytest.mark.parametrize(
    "question",
    [
        "What percentage of my salary does the company contribute to my pension?",
        "Can I bring my dog to the office?",
        "What is the vesting schedule for employee stock options?",
        "How many days of bereavement leave do I get?",
        "Can I get a gym membership refund?",
        "What is the car loan policy?",
        "What is the dress code?",
        "Does the company offer private health insurance?",
        "What is the relocation allowance?",
    ],
)
def test_policy_adjacent_unknown_topics_are_refused(service, question):
    answer = service.answer(question)
    assert answer.answered is False
    assert answer.answer == REFUSAL_ANSWER
    assert answer.citations == ()


def test_question_case_and_punctuation_do_not_change_the_answer(service):
    normal = service.answer("How many days of annual leave do I get?")
    noisy = service.answer("  HOW MANY DAYS OF ANNUAL LEAVE DO I GET???  ")
    assert noisy.answered is True
    assert noisy.answer == normal.answer


def test_question_with_newlines_is_handled(service):
    answer = service.answer("How much\npaternity leave\ndo I get?")
    assert answer.answered is True
    assert "10 working days" in answer.answer


def test_numeric_only_question_is_refused(engine):
    result = engine.search("70000 25000")
    assert result.supported is False
    assert result.hits == ()


def test_very_long_question_does_not_crash(service):
    question = "How many days of annual leave do I get? " + ("extra words " * 60)
    result = service.answer(question)
    assert isinstance(result.answered, bool)


def test_unicode_question_is_refused_safely(service):
    result = service.answer("¿Cuántos días de vacaciones tengo? 养老金")
    assert result.answered is False
    assert result.citations == ()


def test_all_assessment_citations_are_unique_and_exact(service, corpus):
    for question in ASSESSMENT_QUESTIONS:
        result = service.answer(question)
        if not result.answered:
            continue
        seen = set()
        for citation in result.citations:
            key = (citation.doc_id, citation.section, citation.quote)
            assert key not in seen, f"Duplicate citation for: {question}"
            seen.add(key)
            document = corpus.get_document(citation.doc_id)
            section = corpus.get_section(citation.doc_id, citation.section)
            assert citation.quote in document.raw_text
            assert citation.quote in section.body


# ---------------------------------------------------------------------------
# API edge cases
# ---------------------------------------------------------------------------
def test_api_handles_unicode_and_newlines_in_question(client):
    question = "How much paternity leave do I get?\n🙂"
    response = client.post("/ask", json={"question": question})
    assert response.status_code == 200
    assert response.json()["question"] == question
    assert response.json()["answered"] is True


def test_api_rejects_non_json_content_type(client):
    response = client.post(
        "/ask",
        content="question=hello",
        headers={"content-type": "text/plain"},
    )
    assert response.status_code == 422
    assert set(response.json().keys()) == {"error"}


def test_api_rejects_oversized_question(client):
    response = client.post("/ask", json={"question": "x" * 5000})
    assert response.status_code == 422
    assert set(response.json().keys()) == {"error"}


def test_api_method_not_allowed_has_error_shape(client):
    response = client.get("/ask")
    assert response.status_code == 405
    assert set(response.json().keys()) == {"error"}


def test_api_response_is_json_not_plain_text(client):
    response = client.post("/ask", json={"question": "How much paternity leave do I get?"})
    assert response.headers["content-type"].startswith("application/json")


def test_api_duplicate_citation_quotes_are_not_returned_for_q11(client):
    question = (
        "I stayed in a hotel costing NGN 70,000 per night on a domestic work trip. "
        "Is that within the limit, and who needs to approve my claim?"
    )
    body = client.post("/ask", json={"question": question}).json()
    quotes = [(c["doc_id"], c["section"], c["quote"]) for c in body["citations"]]
    assert len(quotes) == len(set(quotes))
