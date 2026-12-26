"""REST API routes."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from app.schemas.ask import (
    AskRequest,
    AskResponse,
    CitationResponse,
    ErrorResponse,
    HealthResponse,
)
from app.services.answer import AnswerService

logger = logging.getLogger(__name__)

router = APIRouter()


def get_answer_service(request: Request) -> AnswerService:
    service = getattr(request.app.state, "answer_service", None)
    if service is None:
        raise RuntimeError("Answer service is not initialized")
    return service


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    return HealthResponse(status="ok")


@router.post(
    "/ask",
    response_model=AskResponse,
    responses={
        400: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
async def ask_question(payload: AskRequest, request: Request) -> AskResponse:
    logger.info("POST /ask received (question length=%d)", len(payload.question))
    service = get_answer_service(request)
    result = await run_in_threadpool(service.answer, payload.question)
    logger.info(
        "POST /ask completed (answered=%s, citations=%d)",
        result.answered,
        len(result.citations),
    )
    return AskResponse(
        question=payload.question,
        answered=result.answered,
        answer=result.answer,
        citations=[
            CitationResponse(
                doc_id=citation.doc_id,
                section=citation.section,
                quote=citation.quote,
            )
            for citation in result.citations
        ],
    )
