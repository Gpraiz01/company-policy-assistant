# API Contract — Company Policy Q&A Assistant

## Endpoints

### `GET /health`

Expected response:

```json
{"status": "ok"}
```

### `POST /ask`

Request:

```json
{"question": "How many days of annual leave do I get?"}
```

Requirements:

- The question must be a string.
- Minimum length: 1 character.
- Maximum length: 1000 characters.
- Return the original question in the response.

Successful answer format:

```json
{
  "question": "How many days of annual leave do I get?",
  "answered": true,
  "answer": "Full-time employees receive 20 working days of paid annual leave per calendar year after completing probation.",
  "citations": [
    {
      "doc_id": "01_annual_leave_policy",
      "section": "3",
      "quote": "Full-time employees receive 20 working days of paid annual leave per calendar year after completing probation."
    }
  ]
}
```

Refusal format:

```json
{
  "question": "What percentage of my salary does the company contribute to my pension?",
  "answered": false,
  "answer": "The policy documents do not contain information about this.",
  "citations": []
}
```

Rules:

- Every factual statement must have supporting evidence.
- Quotes must match the source documents exactly.
- Include every policy document used to formulate an answer.
- Never fabricate citations.
- If evidence is insufficient, refuse.
- Do not silently turn internal errors into refusals.

Invalid request: return HTTP 422 or 400 with:

```json
{"error": "short message"}
```

Internal error: return HTTP 500 with:

```json
{"error": "short message"}
```

## Service

The service listens on port 8000 by default. The port is configurable through the `PORT` environment variable.
