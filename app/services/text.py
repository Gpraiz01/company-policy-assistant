"""Small text helpers shared by retrieval and answer generation.

The helpers are deliberately simple and deterministic: tokenization, light
stemming, question word removal and a small synonym table for common policy
paraphrases.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

TOKEN_PATTERN = re.compile(r"[a-z]+|[0-9]+(?:[.,][0-9]+)*", re.IGNORECASE)

STOPWORDS = frozenset(
    {
        "a", "about", "after", "again", "all", "also", "am", "an", "and", "any",
        "are", "as", "at", "be", "because", "been", "before", "being", "between",
        "both", "but", "by", "can", "could", "did", "do", "does", "doing", "done",
        "down", "during", "each", "few", "for", "from", "further", "get", "gets",
        "got", "had", "has", "have", "having", "he", "her", "here", "hers", "him",
        "his", "how", "i", "if", "in", "into", "is", "it", "its", "just",
        "less", "like", "many", "may", "me", "might", "mine", "more",
        "most", "much", "must", "my", "need", "needed", "needs", "no", "nor",
        "not", "now", "of", "off", "often", "on", "once", "only", "or", "other",
        "our", "ours", "out", "over", "own", "per", "please", "same", "shall",
        "she", "should", "so", "some", "such", "than", "thank", "thanks", "that",
        "the", "their", "theirs", "them", "then", "there", "these", "they",
        "this", "those", "through", "to", "too", "under", "until", "up", "very",
        "was", "we", "were", "what", "when", "where", "which", "while", "who",
        "whom", "whose", "why", "will", "with", "would", "you", "your", "yours",
        "hi", "hello", "tell", "show", "give", "sent", "send", "gave",
        "given", "offer", "offers", "offered", "far", "happen",
        "happens", "happened",
    }
)

# Words that describe the shape of a question or request rather than a policy
# topic. They are ignored when deciding whether the policies cover a question.
GENERIC_QUERY_WORDS = frozenset(
    {
        "calculate", "calculation", "company", "deadline", "describe", "detail",
        "details", "determine", "employee", "employees", "explain", "handle",
        "information", "policy", "policies", "provide", "rule", "rules",
        "treatment", "whether", "within",
    }
)

# Each group lists words that should be treated as close matches in queries.
SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("leave", "vacation", "holiday", "holidays", "timeoff"),
    ("carry", "carryover", "carryover", "carried", "rollover", "roll", "retain"),
    ("sick", "ill", "illness", "sickness", "unwell"),
    ("medical", "doctor", "certificate", "sicknote"),
    ("remote", "wfh", "home", "homeworking", "telework", "teleworking"),
    ("office", "onsite", "workplace", "attendance"),
    ("travel", "trip", "journey", "flight", "flights", "fly"),
    ("international", "abroad", "overseas", "foreign", "outside"),
    ("minimum", "min", "least"),
    ("length", "long", "characters", "character"),
    ("notice", "notify", "notification", "advance", "prior", "ahead", "request", "requested"),
    ("expense", "claim", "claims", "reimbursement", "reimburse", "reimbursed", "receipt", "receipts", "cost", "costs"),
    ("submit", "submission", "submitted", "submitting", "file", "filing"),
    ("stolen", "steal", "stole", "theft", "lost", "lose", "missing", "misplaced"),
    ("laptop", "computer", "device", "equipment"),
    ("training", "learning", "development", "course", "courses", "certification", "certifications", "conference", "conferences", "study"),
    ("year", "yearly", "annual", "annually", "calendar"),
    ("paternity", "father", "fathers", "dad", "paternal", "partner", "partners"),
    ("gift", "gifts", "present", "presents"),
    ("supplier", "suppliers", "vendor", "vendors"),
    ("hotel", "hotels", "accommodation", "lodging", "stay", "overnight"),
    ("limit", "limits", "maximum", "max", "cap", "ceiling"),
    ("approve", "approval", "approvals", "approved", "approving", "authorise", "authorize", "authorisation", "authorization", "signoff"),
    ("salary", "wage", "wages", "payroll", "payment", "payments", "pay", "pays"),
    ("paid", "pay", "pays", "payment"),
    ("resign", "resignation", "resigns", "resigned", "quit", "termination", "terminate"),
    ("complete", "completing", "completion", "completed", "finish", "finished"),
    ("fund", "funded", "funding", "pay", "pays"),
    ("worth", "value", "valued", "cost"),
    ("keep", "kept", "keeping"),
    ("use", "used", "using", "uses"),
    ("owe", "owed", "owes", "repay", "repays", "repayment", "repayable"),
)


def stem(word: str) -> str:
    """Return a lightweight stem for an English word."""
    w = word.lower()
    if len(w) <= 3:
        return w
    if w.endswith("ies") and len(w) > 4:
        w = w[:-3] + "y"
    elif w.endswith("s") and not w.endswith("ss") and len(w) > 3:
        w = w[:-1]

    if w.endswith("ied") and len(w) > 4:
        w = w[:-3] + "y"
    elif w.endswith("ation") and len(w) > 6:
        w = w[:-5]
    elif w.endswith("ion") and len(w) > 5:
        w = w[:-3]
    elif w.endswith("ing") and len(w) > 5:
        w = w[:-3]
    elif w.endswith("ed") and len(w) > 4:
        w = w[:-2]
    elif w.endswith("ly") and len(w) > 4:
        w = w[:-2]

    # submitted -> submitt -> submit
    if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "aeiou":
        w = w[:-1]
    return w


def tokenize(text: str) -> list[str]:
    """Split text into lower-case word and number tokens."""
    tokens: list[str] = []
    for match in TOKEN_PATTERN.finditer(text.lower()):
        token = match.group(0).replace(",", "")
        tokens.append(token)
    return tokens


def _build_expansions() -> dict[str, frozenset[str]]:
    mapping: dict[str, set[str]] = {}
    for group in SYNONYM_GROUPS:
        stems = {stem(word) for word in group}
        for item in stems:
            mapping.setdefault(item, set()).update(stems - {item})
    return {key: frozenset(value) for key, value in mapping.items()}


EXPANSIONS: dict[str, frozenset[str]] = _build_expansions()


def is_numeric(token: str) -> bool:
    return token.isdigit() or bool(re.fullmatch(r"[0-9]+(?:[.,][0-9]+)*", token))


def content_tokens(text: str) -> list[str]:
    """Return all tokens that are not stopwords."""
    return [token for token in tokenize(text) if token not in STOPWORDS]


def salient_query_tokens(question: str) -> list[str]:
    """Return unique, meaningful question tokens in their original form."""
    seen: dict[str, None] = {}
    for token in tokenize(question):
        if is_numeric(token):
            continue
        if token in STOPWORDS or token in GENERIC_QUERY_WORDS:
            continue
        seen.setdefault(token, None)
    return list(seen.keys())


def expand_query_weights(question: str) -> dict[str, float]:
    """Map stemmed query terms (and synonyms) to BM25 weights."""
    weights: dict[str, float] = {}
    for token in salient_query_tokens(question):
        base = stem(token)
        weights[base] = max(weights.get(base, 0.0), 1.0)
        for expanded in EXPANSIONS.get(base, ()):
            weights[expanded] = max(weights.get(expanded, 0.0), 0.5)
    return weights


def strip_markdown(text: str) -> str:
    """Remove simple inline Markdown markers for readable answer text."""
    plain = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    plain = re.sub(r"`(.+?)`", r"\1", plain)
    plain = re.sub(r"^\s*[-*]\s+", "", plain)
    return plain.strip()


def all_expansion_stems(token: str) -> set[str]:
    base = stem(token)
    return {base} | set(EXPANSIONS.get(base, ()))


def matched_query_stems(
    query_tokens: Iterable[str], document_tokens: set[str]
) -> list[str]:
    matched: list[str] = []
    for token in query_tokens:
        if all_expansion_stems(token) & document_tokens:
            matched.append(token)
    return matched
