# Company Policy Q&A Assistant

An evidence-grounded employee policy assistant for **Kestrel Nova Ltd**, built with **Python** and **FastAPI**. The service answers employee questions using only the supplied Markdown policy documents. Every factual answer is supported by exact source quotations, and questions that the policies do not cover are refused safely.

> The policy documents are fictional assessment material. Kestrel Nova Ltd is not a real company.

## Project overview

Employees ask questions about annual leave, sick leave, hybrid work, travel, expenses, IT equipment, training, parental leave, gifts and working hours. The assistant:

1. Loads the 10 Markdown policy documents from `data/policies/`.
2. Retrieves the most relevant numbered policy sections with a lightweight BM25 keyword index.
3. Generates a deterministic, extractive answer from the retrieved policy text.
4. Returns citations with the document ID, section number and an exact verbatim quote.
5. Refuses questions when the documents do not contain enough evidence.
6. Handles numeric multi-policy scenarios (hotel limits, expense approvals, certification repayment and gift limits) with explicit calculations.

No database, vector store or LLM is required. The deterministic design keeps dependencies small and makes answers reproducible and auditable.

## Features

- **Policy ingestion:** parses all Markdown files in `data/policies/`, extracts document IDs from filenames and numbered top-level sections (`## N. Heading`), and preserves the raw source text. Malformed files are reported without crashing valid documents.
- **Retrieval:** BM25 ranking over section bodies and headings with light stemming, a small synonym table for common paraphrases, phrase matching and a coverage gate that rejects unrelated questions.
- **Evidence-grounded answers:** extractive answers built from source sentences or bullets. Answers never include invented policy text.
- **Exact citations:** every citation is checked before the response is returned. The quote must exist verbatim in both the source document and the cited section. A failed check raises an internal error (HTTP 500), never a silent refusal.
- **Safe refusal:** unsupported topics such as pension contributions, dogs in the office and employee stock options return the contract refusal message with an empty citation list.
- **Multi-policy reasoning:** questions that need two documents return citations from both. For example, a domestic hotel claim cites the travel policy limit and the expense approval rule.
- **Calculations:** parses thresholds and percentages from the policy text, uses `Decimal` arithmetic, and cites the policy sentences used in the calculation.
- **REST API:** `GET /health` and `POST /ask` follow [`API_CONTRACT.md`](API_CONTRACT.md), including validation errors (HTTP 422) and safe internal errors (HTTP 500).
- **Automated tests:** 147 pytest tests cover ingestion, retrieval, answers, citations, multi-policy reasoning, the API contract, configuration, errors and edge cases.
- **Assessment evaluation:** runs all 15 supplied questions against the live API and writes `evaluation/results.csv`.

## Architecture

```text
Markdown policies (data/policies/*.md)
        |
        v
PolicyLoader (app/services/ingestion.py)
  - document ID, title, raw text
  - numbered sections with exact bodies
        |
        v
RetrievalEngine (app/services/retrieval.py)
  - BM25 index over section bodies and headings
  - stemming, synonyms, phrase bonus
  - coverage gate -> supported / refused
        |
        v
AnswerService (app/services/answer.py)
  - extractive answer selection
  - numeric multi-policy scenarios
  - exact citation verification
        |
        v
FastAPI routes (app/api/routes.py, app/main.py)
  GET /health, POST /ask
  validation errors -> 422 {"error": "..."}
  internal errors   -> 500 {"error": "..."}
```

Design decisions:

- **Deterministic, no LLM:** answers are composed from retrieved policy sentences. There are no API keys or model calls to configure.
- **Verbatim citations:** the citation quote is checked against the raw Markdown source, so `**bold**` markers remain in the quote while the readable answer text is stripped of Markdown.
- **Service separation:** ingestion, retrieval, text helpers, answer generation, schemas, routes and configuration each live in their own module.
- **Dependency injection for tests:** `create_app(answer_service=...)` allows tests to inject a service or simulate internal failures without loading policies or touching the network.

## Project structure

```text
.
├── app/
│   ├── __init__.py
│   ├── __main__.py              # Run the API with `python -m app`
│   ├── main.py                  # FastAPI app factory, error handlers, lifespan
│   ├── api/
│   │   ├── __init__.py
│   │   └── routes.py            # GET /health and POST /ask
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py            # Pydantic Settings from environment variables
│   │   └── logging.py           # Logging configuration
│   ├── schemas/
│   │   ├── __init__.py
│   │   └── ask.py               # Request/response Pydantic models
│   └── services/
│       ├── __init__.py
│       ├── ingestion.py         # Markdown policy loader and section parser
│       ├── retrieval.py         # BM25 retrieval and evidence coverage gate
│       ├── text.py              # Tokenization, stemming, synonyms, helpers
│       └── answer.py            # Extractive answers, scenarios, citation checks
├── data/
│   └── policies/                # 10 supplied Markdown policy documents
├── evaluation/
│   ├── test_questions.csv       # Supplied 15 assessment questions
│   ├── results.csv              # Actual API answers, citations and outcomes
│   └── run_evaluation.py        # Runs the assessment against the live API
├── tests/
│   ├── __init__.py
│   ├── test_ingestion.py
│   ├── test_retrieval.py
│   ├── test_answers.py
│   ├── test_api.py
│   ├── test_multi_policy.py
│   ├── test_edge_cases.py
│   └── test_config.py
├── .env.example                 # Environment variable template
├── .gitignore
├── API_CONTRACT.md              # Mandatory REST API contract
├── README.md
└── requirements.txt
```

## Technology stack

| Component | Choice | Why |
| --- | --- | --- |
| Language | Python 3.11+ | Required stack; the project was tested on Python 3.14 |
| Web API | FastAPI | Request validation and typed responses |
| Server | Uvicorn | Standard ASGI server for FastAPI |
| Data models | Pydantic / pydantic-settings | Request/response contracts and environment configuration |
| Document processing | Standard-library parsing of Markdown files | No extra dependency needed for the supplied policy format |
| Retrieval | Custom lightweight BM25 implementation | Deterministic and easy to replace with vector search later |
| Tests | Pytest + HTTPX | Unit, API and integration tests |
| Evaluation | HTTPX client script | Calls the real running API |

Runtime dependencies: `fastapi`, `uvicorn`, `pydantic`, `pydantic-settings`.
Test/evaluation dependencies: `pytest`, `httpx`.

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

Edit `.env` if you want a different port or policy directory. Never commit the real `.env` file; only `.env.example` is tracked.

## Environment variables

| Variable | Default | Description |
| --- | --- | --- |
| `HOST` | `0.0.0.0` | Server bind address |
| `PORT` | `8000` | Server port (must be 1–65535) |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` |
| `POLICIES_DIR` | `data/policies` | Directory containing Markdown policy documents |

Values are read from environment variables and an optional `.env` file in the working directory. Invalid ports or log levels fail at startup with a clear validation error.

## Running the service

```bash
python -m app
```

The service listens on port **8000** by default. To change it:

```bash
PORT=9000 python -m app
```

PowerShell:

```powershell
$env:PORT = "9000"
python -m app
```

You can also run Uvicorn directly:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## API documentation

The full contract is in [`API_CONTRACT.md`](API_CONTRACT.md). Interactive FastAPI docs are available at `http://127.0.0.1:8000/docs` while the server is running.

### `GET /health`

Response `200`:

```json
{"status": "ok"}
```

### `POST /ask`

Request:

```json
{"question": "How many days of annual leave do I get after my probation ends?"}
```

Validation rules:

- `question` must be a string.
- Minimum length: 1 character.
- Maximum length: 1000 characters.
- Invalid requests return HTTP `422` with `{"error": "short message"}`.

Successful answer example:

```json
{
  "question": "How many days of annual leave do I get after my probation ends?",
  "answered": true,
  "answer": "Full-time employees receive 20 working days of paid annual leave per calendar year after completing probation.",
  "citations": [
    {
      "doc_id": "01_annual_leave_policy",
      "section": "3",
      "quote": "Full-time employees receive **20 working days** of paid annual leave per calendar year after completing probation."
    }
  ]
}
```

Refusal example:

```json
{
  "question": "What percentage of my salary does the company contribute to my pension?",
  "answered": false,
  "answer": "The policy documents do not contain information about this.",
  "citations": []
}
```

Multi-policy answer example (hotel limit and expense approval):

```json
{
  "question": "I stayed in a hotel costing NGN 70,000 per night on a domestic work trip. Is that within the limit, and who needs to approve my claim?",
  "answered": true,
  "answer": "The domestic hotel rate of NGN 70,000 per night is within the maximum domestic hotel rate of NGN 80,000 per night. Because the expense is above NGN 50,000, the expense claim requires line manager and Finance approval.",
  "citations": [
    {
      "doc_id": "04_business_travel_policy",
      "section": "4",
      "quote": "Domestic hotels: maximum **NGN 80,000 per night**."
    },
    {
      "doc_id": "05_expense_reimbursement_policy",
      "section": "3",
      "quote": "Items **above NGN 50,000**: line manager **and** Finance approval."
    }
  ]
}
```

cURL example:

```bash
curl -X POST http://127.0.0.1:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"How many days of paternity leave do I get?"}'
```

PowerShell example:

```powershell
Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/ask" `
  -ContentType "application/json" `
  -Body '{"question":"How many days of paternity leave do I get?"}'
```

Error responses:

- Invalid request: HTTP `422` (or `400` in the contract) with `{"error": "short message"}`.
- Internal error: HTTP `500` with `{"error": "Internal server error"}`. Internal errors are never returned as refusals.

## Testing instructions

Run the full test suite:

```bash
pytest -q
```

Current result on the final code: **147 passed** (one third-party Starlette/httpx deprecation warning only).

Test coverage includes:

- Document loading, section extraction, exact body preservation, malformed/missing files, UTF-8 BOM and CRLF input.
- Retrieval accuracy, synonyms/paraphrases, irrelevant-match rejection and unsupported questions.
- Answer generation, refusal behaviour, citation verification and rejection of invented quotes.
- Multi-policy questions 11 and 12, including calculations and boundary cases.
- API health, contract format, request validation, error shapes, internal errors and log hygiene.
- Configuration defaults, environment overrides and invalid environment values.

## Evaluation methodology

The supplied `evaluation/test_questions.csv` contains 15 questions in a tab-separated, headerless format. `evaluation/run_evaluation.py` reads that file and sends each question to the **actual running API** (`POST /ask`) over HTTP.

Steps to reproduce:

```bash
# Terminal 1: start the API
python -m app

# Terminal 2: run all 15 questions against http://127.0.0.1:8000
python evaluation/run_evaluation.py --base-url http://127.0.0.1:8000
```

The evaluation does **not** mark a question correct just because HTTP status is 200. For every question it checks:

1. **Expected refusal:** questions 13, 14 and 15 expect `answered: false`, the exact refusal message and an empty citation list. If the API answers, the outcome is `missed_refusal`. If the API refuses a supported question, the outcome is `wrong_refusal`.
2. **Required facts:** each supported question has ground-truth facts read from the policy documents (for example, "20 working days", "50%", "NGN 150,000").
3. **Required citations:** each question must cite every needed document and section.
4. **Verbatim quote check:** each returned quote must exist exactly in the raw policy document and in the cited section. A fabricated or altered quote makes the outcome `incorrect`.
5. **Outcome assignment:** `correct`, `partially_correct`, `incorrect`, `correct_refusal`, `wrong_refusal` or `missed_refusal`. Notes record missing facts, missing citations and the policy basis.

`evaluation/results.csv` has the columns:
`id`, `question`, `answered`, `answer`, `citations`, `outcome`, `notes`.

## Assessment results

These are the actual final results from running `evaluation/run_evaluation.py` against the live API on port 8000.

| Metric | Count |
| --- | --- |
| Total questions | 15 |
| Correct answers | **12** |
| Correct refusals | **3** |
| Partially correct answers | **0** |
| Incorrect answers | **0** |
| Wrong refusals | **0** |
| Missed refusals | **0** |
| **Total failures** | **0** |

Per-question summary:

| ID | Topic | Answered | Outcome | Citations |
| --- | --- | --- | --- | --- |
| 1 | Annual leave entitlement after probation | Yes | correct | `01_annual_leave_policy` §3 |
| 2 | Annual leave carryover limit and deadline | Yes | correct | `01_annual_leave_policy` §5 |
| 3 | Medical certificate requirement | Yes | correct | `02_sick_leave_policy` §3 |
| 4 | Office attendance days | Yes | correct | `03_remote_and_hybrid_work_policy` §1 |
| 5 | International travel notice | Yes | correct | `04_business_travel_policy` §2 |
| 6 | Expense submission deadline | Yes | correct | `05_expense_reimbursement_policy` §2 |
| 7 | Lost company laptop | Yes | correct | `06_it_equipment_and_security_policy` §2 |
| 8 | Training and course budget | Yes | correct | `07_learning_and_development_policy` §1 |
| 9 | Paternity leave | Yes | correct | `08_parental_leave_policy` §2 |
| 10 | Supplier gift worth NGN 25,000 | Yes | correct | `09_code_of_conduct_gifts_policy` §2 |
| 11 | Domestic hotel limit and claim approval | Yes | correct | `04_business_travel_policy` §4, `05_expense_reimbursement_policy` §3 |
| 12 | Certification repayment and unused annual leave | Yes | correct | `07_learning_and_development_policy` §4, `01_annual_leave_policy` §6 |
| 13 | Pension contribution percentage | No | correct_refusal | none |
| 14 | Bringing a dog to the office | No | correct_refusal | none |
| 15 | Employee stock-option vesting schedule | No | correct_refusal | none |

Full answers, citations and evaluation notes are in [`evaluation/results.csv`](evaluation/results.csv).

Key multi-policy results:

- **Question 11:** NGN 70,000 per night is within the domestic hotel limit of NGN 80,000 per night. Because the expense is above NGN 50,000, the claim requires line manager and Finance approval. Both policies are cited.
- **Question 12:** NGN 300,000 exceeds NGN 200,000 and the resignation is within 12 months, so 50% is repaid: **NGN 150,000**. Unused accrued annual leave is paid out at the employee's basic daily rate in the final salary; excess leave is deducted. Both policies are cited.

## Security and privacy notes

- No API keys, tokens or credentials are stored in the source code or in Git.
- Configuration comes from environment variables / `.env`; `.env` and virtual environments are ignored by Git.
- Logs record question length and response status/citation counts, not the full question text. Error responses do not expose exception messages or stack traces.
- Request validation limits questions to 1–1000 characters and returns a consistent `{"error": "..."}` body.
- Every citation is verified against the source Markdown before an answer is returned.

## Known limitations

- **Lexical retrieval only:** synonyms and paraphrases are handled with a small hand-built table. Very different wording, idioms or questions without shared keywords can be refused even when related policy text exists.
- **Extractive answers:** answers are composed from policy sentences rather than generated conversationally. They are accurate but sometimes terse, and they do not rephrase complex policy language.
- **Numeric scenario patterns:** hotel/approval, gift and certification repayment calculations depend on the policy sentence patterns present in the supplied documents. New policy formats or new numeric rule types need new parsing patterns.
- **No currency conversion:** the assistant does not convert between NGN and USD. It only compares amounts in the same currency and does not invent exchange rates.
- **Document format requirement:** policy files need a `# Title` line and numbered `## N. Heading` sections. Other formats are reported as malformed.
- **Single in-memory process:** policies are loaded at startup into memory. There is no database, persistence layer, authentication, rate limiting or multi-worker coordination.
- **Assessment question file format:** the supplied `test_questions.csv` uses tabs and has no header row; the evaluation runner handles this format.

## Future improvements

- Add optional vector/semantic retrieval (for example sentence embeddings) behind the existing `RetrievalEngine` interface for better paraphrase handling.
- Add an optional LLM answer layer that receives only retrieved evidence and still requires exact citation verification, with the current deterministic extractive mode as a fallback.
- Expand parsing for more numeric policy rules and structured policy metadata.
- Add caching and precomputed indexes for larger policy corpora.
- Add authentication, rate limiting and audit logging for production deployment.
- Add container packaging and a CI workflow that runs `pytest` and regenerates `evaluation/results.csv`.
