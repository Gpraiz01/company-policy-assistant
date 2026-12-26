"""FastAPI application entry point."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import __version__
from app.api.routes import router as api_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.services.answer import AnswerService
from app.services.ingestion import load_policies
from app.services.retrieval import RetrievalEngine

logger = logging.getLogger(__name__)

VALIDATION_ERROR_MESSAGE = (
    "Invalid request: provide a JSON body with a 'question' string of 1 to 1000 characters."
)
INTERNAL_ERROR_MESSAGE = "Internal server error"


def create_app(answer_service: AnswerService | None = None) -> FastAPI:
    """Create the FastAPI application.

    Tests can inject an answer service to avoid loading policy files or to
    simulate internal failures.
    """

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        settings = get_settings()
        configure_logging(settings.log_level)
        if answer_service is None:
            logger.info("Loading policy documents from %s", settings.policies_dir)
            corpus = load_policies(settings.policies_dir)
            engine = RetrievalEngine(corpus)
            application.state.answer_service = AnswerService(engine, corpus)
        else:
            application.state.answer_service = answer_service
        logger.info("Policy assistant is ready")
        yield
        logger.info("Policy assistant is shutting down")

    application = FastAPI(
        title="Company Policy Q&A Assistant",
        description="Evidence-grounded Q&A for Kestrel Nova Ltd policy documents.",
        version=__version__,
        lifespan=lifespan,
    )
    application.include_router(api_router)

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, _exc: RequestValidationError
    ) -> JSONResponse:
        logger.warning("Invalid request to %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=422,
            content={"error": VALIDATION_ERROR_MESSAGE},
        )

    @application.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": str(exc.detail)},
            headers=getattr(exc, "headers", None),
        )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request, _exc: Exception
    ) -> JSONResponse:
        logger.exception(
            "Unhandled error while processing %s %s", request.method, request.url.path
        )
        return JSONResponse(
            status_code=500,
            content={"error": INTERNAL_ERROR_MESSAGE},
        )

    return application


app = create_app()
