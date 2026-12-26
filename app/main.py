"""FastAPI application entry point.

Routes are added in later development tasks.
"""

from fastapi import FastAPI

from app import __version__

app = FastAPI(
    title="Company Policy Q&A Assistant",
    description="Evidence-grounded Q&A for Kestrel Nova Ltd policy documents.",
    version=__version__,
)
