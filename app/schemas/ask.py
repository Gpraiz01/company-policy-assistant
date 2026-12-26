"""Request and response schemas for the REST API."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class AskRequest(BaseModel):
    """Request body for POST /ask."""

    model_config = ConfigDict(str_strip_whitespace=False)

    question: str = Field(
        ...,
        min_length=1,
        max_length=1000,
        description="Employee question about company policy (1 to 1000 characters).",
    )


class CitationResponse(BaseModel):
    """One exact source quotation supporting an answer."""

    doc_id: str
    section: str
    quote: str


class AskResponse(BaseModel):
    """Response body for POST /ask."""

    question: str
    answered: bool
    answer: str
    citations: list[CitationResponse]


class HealthResponse(BaseModel):
    """Response body for GET /health."""

    status: str = "ok"


class ErrorResponse(BaseModel):
    """Error response body."""

    error: str
