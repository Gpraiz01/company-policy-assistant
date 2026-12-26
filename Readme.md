# Company Policy Q&A Assistant

An evidence-grounded employee policy assistant for Kestrel Nova Ltd, built with Python and FastAPI. It answers employee questions using only the supplied company policy documents, cites the exact source for every answer, and refuses questions that the policies do not cover.

## Project status

- **TASK 1 — Project setup:** complete (project structure, dependencies, environment configuration, base README).
- **TASK 2 onward:** in progress.

> **Missing supplied files:** The repository currently does not contain the 10 Markdown policy documents in `data/policies/`, `evaluation/test_questions.csv`, or the original `API_CONTRACT.md`. `API_CONTRACT.md` in this repository was written from the contract supplied in the project brief. Policy documents and the question list must be added before ingestion (TASK 2) and evaluation (TASK 8) can run. They are not invented here.

## Technology stack

- Python 3.11+
- FastAPI
- Pydantic / Pydantic Settings
- Uvicorn
- Pytest and HTTPX (tests)

## Project structure

```text
.
├── app/
│   ├── __init__.py
│   ├── __main__.py          # Run the API with `python -m app`
│   ├── main.py              # FastAPI application entry point
│   ├── api/                 # REST API routes (TASK 5)
│   ├── core/                # Configuration and shared helpers
│   ├── schemas/             # Request and response schemas (TASK 5)
│   └── services/            # Ingestion, retrieval, answer generation (TASK 2-4)
├── data/
│   └── policies/            # Markdown policy documents
├── evaluation/              # Assessment questions, results and runner (TASK 8)
├── tests/                   # Automated tests
├── .env.example             # Environment variable template
├── .gitignore
├── API_CONTRACT.md          # Mandatory REST API contract
├── requirements.txt
└── Readme.md
```

## Installation

### Linux / macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

## Environment variables

| Variable | Default | Description |
| --- | --- | --- |
| `HOST` | `0.0.0.0` | Server bind address |
| `PORT` | `8000` | Server port |
| `LOG_LEVEL` | `INFO` | Python logging level |
| `POLICIES_DIR` | `data/policies` | Directory with Markdown policy documents |

Never commit the real `.env` file. Only `.env.example` is tracked.

## Running the service

```bash
python -m app
```

The API listens on port 8000 by default (configurable with `PORT`). API endpoints and examples are documented in [`API_CONTRACT.md`](API_CONTRACT.md) and will be fully documented in the final README.

## Testing

```bash
pytest
```
