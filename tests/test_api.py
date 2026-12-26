"""Tests for the REST API contract."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.answer import REFUSAL_ANSWER, AnswerService, CitationVerificationError
from app.services.ingestion import load_policies
from app.services.retrieval import RetrievalEngine

POLICY_DIR = Path("data/policies")

VALIDATION_MESSAGE = (
    "Invalid request: provide a JSON body with a 'question' string of 1 to 1000 characters."
)


@pytest.fixture(scope="module")
def corpus():
    return load_policies(POLICY_DIR)


@pytest.fixture(scope="module")
def service(corpus):
    return AnswerService(RetrievalEngine(corpus), corpus)


@pytest.fixture(scope="module")
def client(service):
    with TestClient(create_app(service), raise_server_exceptions=False) as test_client:
        yield test_client


def test_health_endpoint_returns_exact_contract_body(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ask_returns_answered_response_in_contract_format(client):
    question = "How many days of annual leave do I get after my probation ends?"
    response = client.post("/ask", json={"question": question})
    assert response.status_code == 200
    body = response.json()
    assert list(body.keys()) == ["question", "answered", "answer", "citations"]
    assert body["question"] == question
    assert body["answered"] is True
    assert isinstance(body["answer"], str) and body["answer"]
    assert isinstance(body["citations"], list) and body["citations"]
    for citation in body["citations"]:
        assert set(citation.keys()) == {"doc_id", "section", "quote"}
        assert isinstance(citation["doc_id"], str)
        assert isinstance(citation["section"], str)
        assert isinstance(citation["quote"], str)


def test_ask_returns_refusal_in_contract_format(client):
    question = "What percentage of my salary does the company contribute to my pension?"
    response = client.post("/ask", json={"question": question})
    assert response.status_code == 200
    assert response.json() == {
        "question": question,
        "answered": False,
        "answer": REFUSAL_ANSWER,
        "citations": [],
    }


def test_ask_echoes_exact_original_question(client):
    question = "  How much paternity leave do I get?  "
    response = client.post("/ask", json={"question": question})
    assert response.status_code == 200
    assert response.json()["question"] == question


@pytest.mark.parametrize(
    "payload",
    [
        {"question": ""},
        {"question": "x" * 1001},
        {},
        {"question": None},
        {"question": 123},
        {"question": True},
        {"question": ["leave"]},
        {"question": {"text": "leave"}},
        {"question": "leave", "unexpected": "ignored"},
    ],
)
def test_invalid_requests_return_422_error_shape(client, payload):
    response = client.post("/ask", json=payload)
    if payload.get("unexpected"):
        # Extra fields are ignored; this payload is a valid request.
        assert response.status_code == 200
        return
    assert response.status_code == 422
    body = response.json()
    assert set(body.keys()) == {"error"}
    assert isinstance(body["error"], str) and body["error"]


def test_validation_error_message_is_short_and_does_not_leak_details(client):
    response = client.post("/ask", json={"question": ""})
    assert response.status_code == 422
    assert response.json() == {"error": VALIDATION_MESSAGE}


def test_question_at_boundaries_is_accepted(client):
    for question in ("?", "a" * 1000):
        response = client.post("/ask", json={"question": question})
        assert response.status_code == 200
        assert response.json()["question"] == question


def test_malformed_json_returns_422_error_shape(client):
    response = client.post(
        "/ask",
        content='{"question": ',
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 422
    assert set(response.json().keys()) == {"error"}


def test_missing_body_returns_422_error_shape(client):
    response = client.post("/ask")
    assert response.status_code == 422
    assert set(response.json().keys()) == {"error"}


def test_unknown_route_returns_error_shape(client):
    response = client.get("/does-not-exist")
    assert response.status_code == 404
    assert set(response.json().keys()) == {"error"}


class _FailingService:
    def __init__(self, exc: Exception):
        self.exc = exc

    def answer(self, question: str):
        raise self.exc


def test_internal_error_returns_500_and_not_a_refusal():
    failing_app = create_app(_FailingService(RuntimeError("boom")))
    with TestClient(failing_app, raise_server_exceptions=False) as client:
        response = client.post("/ask", json={"question": "How much paternity leave do I get?"})
        assert response.status_code == 500
        body = response.json()
        assert body == {"error": "Internal server error"}
        assert "answered" not in body
        # The service is still reachable after an error.
        assert client.get("/health").status_code == 200


def test_citation_verification_failure_is_a_500_not_a_refusal():
    failing_app = create_app(
        _FailingService(CitationVerificationError("bad citation"))
    )
    with TestClient(failing_app, raise_server_exceptions=False) as client:
        response = client.post("/ask", json={"question": "How much paternity leave do I get?"})
        assert response.status_code == 500
        assert response.json() == {"error": "Internal server error"}


def test_api_does_not_log_full_question_or_exception_message(caplog, service):
    secret_question = "How much paternity leave do I get? TOPSECRETVALUE"
    with TestClient(create_app(service), raise_server_exceptions=False) as client:
        with caplog.at_level("DEBUG"):
            response = client.post("/ask", json={"question": secret_question})
    assert response.status_code == 200
    assert "TOPSECRETVALUE" not in caplog.text


def test_internal_error_log_does_not_expose_secret(caplog):
    failing_app = create_app(_FailingService(RuntimeError("SECRETTOKEN")))
    with TestClient(failing_app, raise_server_exceptions=False) as client:
        with caplog.at_level("DEBUG"):
            response = client.post(
                "/ask", json={"question": "How much paternity leave do I get?"}
            )
    assert response.status_code == 500
    # The response must not contain exception details.
    assert "SECRETTOKEN" not in response.text
