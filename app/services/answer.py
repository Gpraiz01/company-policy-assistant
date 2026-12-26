"""Evidence-grounded answer generation with citations and safe refusal.

Answers are extractive and deterministic: they use only text from the policy
documents. Each answer statement is linked to a citation whose quote is an
exact substring of the source Markdown. A small number of numeric policy
scenarios (hotel limits, expense approvals, certification repayment and gift
limits) are handled with explicit calculations based on parsed source rules.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from app.services.ingestion import PolicyCorpus, PolicySection
from app.services.retrieval import RetrievalEngine, RetrievalResult
from app.services.text import (
    EXPANSIONS,
    all_expansion_stems,
    salient_query_tokens,
    stem,
    strip_markdown,
    tokenize,
)

REFUSAL_ANSWER = "The policy documents do not contain information about this."

_BULLET_PREFIX = re.compile(r"^\s*[-*]\s+")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_AMOUNT_PATTERN = re.compile(
    r"(?P<currency>NGN|USD|₦)\s*(?P<amount>\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_MONTHS_PATTERN = re.compile(r"(\d+)\s*months?\b", re.IGNORECASE)


class CitationVerificationError(Exception):
    """Raised when a generated citation is not an exact source quotation."""


@dataclass(frozen=True)
class Citation:
    doc_id: str
    section: str
    quote: str


@dataclass(frozen=True)
class AnswerResult:
    answered: bool
    answer: str
    citations: tuple[Citation, ...] = ()


@dataclass(frozen=True)
class Statement:
    """One bullet or sentence from a policy section."""

    doc_id: str
    doc_title: str
    section: str
    heading: str
    raw_text: str
    plain_text: str
    order: int


def build_statements(section: PolicySection, start_order: int = 0) -> list[Statement]:
    """Split a section body into bullet/sentence statements, preserving raw text."""
    statements: list[Statement] = []
    order = start_order
    for line in section.body.splitlines():
        line = line.strip()
        if not line:
            continue
        line = _BULLET_PREFIX.sub("", line)
        for part in _SENTENCE_SPLIT.split(line):
            raw = part.strip()
            if not raw:
                continue
            statements.append(
                Statement(
                    doc_id=section.doc_id,
                    doc_title=section.doc_title,
                    section=section.section,
                    heading=section.heading,
                    raw_text=raw,
                    plain_text=strip_markdown(raw),
                    order=order,
                )
            )
            order += 1
    return statements


def _parse_amounts(text: str) -> list[tuple[str, Decimal, str]]:
    amounts: list[tuple[str, Decimal, str]] = []
    for match in _AMOUNT_PATTERN.finditer(text):
        currency = match.group("currency").upper()
        if currency == "₦":
            currency = "NGN"
        raw_value = match.group("amount").replace(",", "")
        try:
            value = Decimal(raw_value)
        except InvalidOperation:
            continue
        amounts.append((currency, value, match.group(0)))
    return amounts


def _parse_months(text: str) -> list[int]:
    return [int(match.group(1)) for match in _MONTHS_PATTERN.finditer(text)]


def _format_amount(currency: str, value: Decimal) -> str:
    if value == value.to_integral_value():
        formatted = f"{int(value):,}"
    else:
        formatted = f"{value.normalize():,f}".rstrip("0").rstrip(".")
    return f"{currency} {formatted}"


class AnswerService:
    """Generate cited answers from retrieved policy evidence."""

    statement_relative_cutoff = 0.55
    max_statements = 3

    def __init__(self, retrieval: RetrievalEngine, corpus: PolicyCorpus | None = None) -> None:
        self.retrieval = retrieval
        self.corpus = corpus or retrieval.corpus
        self._section_statements: dict[tuple[str, str], list[Statement]] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def answer(self, question: str) -> AnswerResult:
        """Answer *question* from the policy corpus, or refuse safely."""
        retrieval_result = self.retrieval.search(question)
        if not retrieval_result.supported:
            return self._refusal()

        scenario = self._try_hotel_and_approval(question)
        if scenario is None:
            scenario = self._try_repayment(question)
        if scenario is None:
            scenario = self._try_gift(question)
        if scenario is not None:
            return self._finalize(scenario)

        return self._finalize(self._extractive_answer(question, retrieval_result))

    # ------------------------------------------------------------------
    # Statement and scoring helpers
    # ------------------------------------------------------------------
    def _statements_for(self, section: PolicySection) -> list[Statement]:
        key = (section.doc_id, section.section)
        if key not in self._section_statements:
            self._section_statements[key] = build_statements(section)
        return self._section_statements[key]

    def _all_statements(self) -> list[tuple[PolicySection, Statement]]:
        rows: list[tuple[PolicySection, Statement]] = []
        for section in self.corpus.sections:
            for statement in self._statements_for(section):
                rows.append((section, statement))
        return rows

    def _query_weights(self, question: str) -> dict[str, float]:
        weights: dict[str, float] = {}
        for token in salient_query_tokens(question):
            base = stem(token)
            weights[base] = max(
                weights.get(base, 0.0), self.retrieval.term_idf(base)
            )
            for expanded in EXPANSIONS.get(base, ()):
                weights[expanded] = max(
                    weights.get(expanded, 0.0),
                    0.5 * self.retrieval.term_idf(expanded),
                )
        return weights

    def _statement_score(self, statement: Statement, weights: dict[str, float]) -> float:
        tokens = {stem(token) for token in tokenize(statement.plain_text)}
        heading_tokens = {
            stem(token) for token in tokenize(statement.heading)
        }
        score = 0.0
        for term, weight in weights.items():
            if term in tokens:
                score += weight
            elif term in heading_tokens:
                # Heading context helps, but must not outweigh the statement text.
                score += 0.25 * weight
        return score

    @staticmethod
    def _matched_query_tokens(
        statement: Statement, query_tokens: list[str]
    ) -> set[str]:
        tokens = {stem(token) for token in tokenize(statement.plain_text)}
        matched: set[str] = set()
        for token in query_tokens:
            if all_expansion_stems(token) & tokens:
                matched.add(token)
        return matched

    def _extractive_answer(
        self, question: str, retrieval_result: RetrievalResult
    ) -> AnswerResult:
        weights = self._query_weights(question)
        query_tokens = salient_query_tokens(question)
        if not weights or not retrieval_result.hits:
            return self._refusal()

        primary = retrieval_result.hits[0]
        statements = self._statements_for(primary.section)
        if not statements:
            return self._refusal()
        if len(statements) <= 2:
            # A very short section is focused on one topic; its heading gives
            # the context, so include every statement in source order.
            citations = tuple(
                Citation(
                    doc_id=stmt.doc_id,
                    section=stmt.section,
                    quote=stmt.raw_text,
                )
                for stmt in statements
            )
            return AnswerResult(
                answered=True,
                answer=" ".join(stmt.plain_text for stmt in statements),
                citations=citations,
            )

        scored: list[tuple[float, Statement, set[str]]] = []
        for statement in statements:
            score = self._statement_score(statement, weights)
            if score <= 0:
                continue
            scored.append(
                (
                    score,
                    statement,
                    self._matched_query_tokens(statement, query_tokens),
                )
            )
        if not scored:
            return self._refusal()

        top_score = max(score for score, _, _ in scored)
        cutoff = max(top_score * self.statement_relative_cutoff, 0.5)
        main = sorted(
            (row for row in scored if row[0] >= cutoff),
            key=lambda row: (-row[0], row[1].order),
        )[: self.max_statements]
        selected = list(main)

        # Add a statement when it covers a meaningful question token that the
        # main statements do not cover yet (for example a second clause such
        # as "when do I have to use them?").
        if len(selected) < self.max_statements:
            covered_tokens: set[str] = set()
            for _, _, matched in selected:
                covered_tokens.update(matched)
            selected_orders = {stmt.order for _, stmt, _ in selected}
            secondary_cutoff = max(top_score * 0.25, 0.5)
            extras = sorted(
                (
                    row
                    for row in scored
                    if row[1].order not in selected_orders
                    and row[0] >= secondary_cutoff
                    and row[2] - covered_tokens
                ),
                key=lambda row: (-row[0], row[1].order),
            )
            for row in extras:
                if len(selected) >= self.max_statements:
                    break
                if row[2] - covered_tokens:
                    selected.append(row)
                    covered_tokens.update(row[2])

        selected_statements = sorted(
            (stmt for _, stmt, _ in selected), key=lambda stmt: stmt.order
        )
        if not selected_statements:
            return self._refusal()

        answer_text = " ".join(stmt.plain_text for stmt in selected_statements)
        citations = tuple(
            Citation(
                doc_id=stmt.doc_id,
                section=stmt.section,
                quote=stmt.raw_text,
            )
            for stmt in selected_statements
        )
        return AnswerResult(answered=True, answer=answer_text, citations=citations)

    # ------------------------------------------------------------------
    # Multi-policy numeric scenarios
    # ------------------------------------------------------------------
    def _try_hotel_and_approval(self, question: str) -> AnswerResult | None:
        lowered = question.lower()
        if not any(word in lowered for word in ("hotel", "accommodation")):
            return None
        amounts = _parse_amounts(question)
        if not amounts:
            return None
        currency, amount, _ = amounts[0]

        if "domestic" in lowered:
            kind = "domestic"
        elif "international" in lowered:
            kind = "international"
        else:
            kind = "domestic" if currency == "NGN" else "international"

        limit_match: tuple[Statement, Decimal] | None = None
        limit_pattern = re.compile(
            r"^(Domestic|International)\s+hotels?:\s*maximum\s+"
            r"(NGN|USD)\s*([\d,]+)\s+per night\.?$",
            re.IGNORECASE,
        )
        for _, statement in self._all_statements():
            match = limit_pattern.match(statement.plain_text)
            if not match:
                continue
            if match.group(1).lower() != kind:
                continue
            if match.group(2).upper() != currency:
                continue
            limit_amount = Decimal(match.group(3).replace(",", ""))
            limit_match = (statement, limit_amount)
            break
        if limit_match is None:
            return None

        limit_statement, limit_amount = limit_match
        user_amount_text = _format_amount(currency, amount)
        limit_amount_text = _format_amount(currency, limit_amount)
        if amount <= limit_amount:
            limit_sentence = (
                f"The {kind} hotel rate of {user_amount_text} per night is within "
                f"the maximum {kind} hotel rate of {limit_amount_text} per night."
            )
        else:
            limit_sentence = (
                f"The {kind} hotel rate of {user_amount_text} per night is above "
                f"the maximum {kind} hotel rate of {limit_amount_text} per night."
            )

        approval_match: tuple[Statement, str, Decimal, str] | None = None
        approval_pattern = re.compile(
            r"^Items\s+(above|up\s+to)\s+(NGN|USD)\s*([\d,]+):\s*(.+?)\.?$",
            re.IGNORECASE,
        )
        for _, statement in self._all_statements():
            match = approval_pattern.match(statement.plain_text)
            if not match:
                continue
            comparison = match.group(1).lower().replace("  ", " ")
            rule_currency = match.group(2).upper()
            threshold = Decimal(match.group(3).replace(",", ""))
            approvers = match.group(4).strip().rstrip(".")
            if rule_currency != currency:
                continue
            applies = amount > threshold if comparison == "above" else amount <= threshold
            if applies:
                approval_match = (statement, comparison, threshold, approvers)
                break
        if approval_match is None:
            return None

        approval_statement, comparison, threshold, approvers = approval_match
        threshold_text = _format_amount(currency, threshold)
        if comparison == "above":
            approval_sentence = (
                f"Because the expense is above {threshold_text}, the expense claim "
                f"requires {approvers}."
            )
        else:
            approval_sentence = (
                f"Because the expense is up to {threshold_text}, the expense claim "
                f"requires {approvers}."
            )

        return AnswerResult(
            answered=True,
            answer=f"{limit_sentence} {approval_sentence}",
            citations=(
                Citation(
                    doc_id=limit_statement.doc_id,
                    section=limit_statement.section,
                    quote=limit_statement.raw_text,
                ),
                Citation(
                    doc_id=approval_statement.doc_id,
                    section=approval_statement.section,
                    quote=approval_statement.raw_text,
                ),
            ),
        )

    def _try_repayment(self, question: str) -> AnswerResult | None:
        lowered = question.lower()
        if not any(word in lowered for word in ("resign", "repay", "repayable", "owe")):
            return None
        amounts = _parse_amounts(question)
        months_values = _parse_months(question)
        if not amounts or not months_values:
            return None
        currency, amount, _ = amounts[0]
        months = months_values[0]

        rule_pattern = re.compile(
            r"^If the company pays for a single course or certification costing "
            r"more than\s+(NGN|USD)\s*([\d,]+),\s*and the employee resigns within\s+"
            r"(\d+)\s+months of completing it,\s*the employee must repay\s+"
            r"(\d+)%\s+of the cost\.?$",
            re.IGNORECASE,
        )
        rule_statement: Statement | None = None
        threshold = Decimal(0)
        window_months = 0
        percent = Decimal(0)
        for _, statement in self._all_statements():
            match = rule_pattern.match(statement.plain_text)
            if not match:
                continue
            if match.group(1).upper() != currency:
                continue
            rule_statement = statement
            threshold = Decimal(match.group(2).replace(",", ""))
            window_months = int(match.group(3))
            percent = Decimal(match.group(4))
            break
        if rule_statement is None:
            return None

        section = self.corpus.get_section(rule_statement.doc_id, rule_statement.section)
        if section is None:
            return None
        section_statements = self._statements_for(section)

        answers: list[str] = []
        citations: list[Citation] = []
        repayment_required = amount > threshold and months <= window_months

        if repayment_required:
            repayment = (amount * percent) / Decimal(100)
            answers.append(
                f"Because the certification cost {_format_amount(currency, amount)} "
                f"is more than {_format_amount(currency, threshold)} and the "
                f"resignation is within {window_months} months of completion, "
                f"{percent.normalize():f}% of the cost must be repaid: "
                f"{_format_amount(currency, repayment)}."
            )
        elif amount <= threshold:
            answers.append(
                f"No repayment is required because the certification cost "
                f"{_format_amount(currency, amount)} is not more than "
                f"{_format_amount(currency, threshold)}."
            )
        else:
            answers.append(
                f"No repayment is required because the resignation is more than "
                f"{window_months} months after completing the certification."
            )
        citations.append(
            Citation(
                doc_id=rule_statement.doc_id,
                section=rule_statement.section,
                quote=rule_statement.raw_text,
            )
        )

        if repayment_required:
            for statement in section_statements:
                if "deducted from the final salary" in statement.plain_text.lower():
                    answers.append(statement.plain_text)
                    citations.append(
                        Citation(
                            doc_id=statement.doc_id,
                            section=statement.section,
                            quote=statement.raw_text,
                        )
                    )
                    break

        asks_about_leave = "leave" in lowered
        if not asks_about_leave:
            return AnswerResult(
                answered=True,
                answer=" ".join(answers),
                citations=tuple(citations),
            )

        leave_section = self._find_unused_leave_section()
        if leave_section is None:
            return None
        leave_statements = [
            statement
            for statement in self._statements_for(leave_section)
            if any(
                phrase in statement.plain_text.lower()
                for phrase in (
                    "unused annual leave",
                    "paid out",
                    "in excess of the accrued",
                )
            )
        ]
        if not leave_statements:
            return None
        for statement in leave_statements:
            answers.append(statement.plain_text)
            citations.append(
                Citation(
                    doc_id=statement.doc_id,
                    section=statement.section,
                    quote=statement.raw_text,
                )
            )

        return AnswerResult(
            answered=True,
            answer=" ".join(answers),
            citations=tuple(citations),
        )

    def _find_unused_leave_section(self) -> PolicySection | None:
        for section in self.corpus.sections:
            body = section.body.lower()
            if (
                "unused annual leave" in body
                and ("employment ends" in body or "final salary" in body)
            ):
                return section
        return None

    def _try_gift(self, question: str) -> AnswerResult | None:
        lowered = question.lower()
        if "gift" not in lowered and "present" not in lowered:
            return None

        if any(word in lowered for word in ("cash", "voucher", "gift card")):
            for _, statement in self._all_statements():
                if "cash, vouchers and gift cards must never be accepted" in statement.plain_text.lower():
                    citation = Citation(
                        doc_id=statement.doc_id,
                        section=statement.section,
                        quote=statement.raw_text,
                    )
                    return AnswerResult(
                        answered=True,
                        answer=statement.plain_text,
                        citations=(citation,),
                    )

        amounts = _parse_amounts(question)
        if not amounts:
            return None
        currency, amount, _ = amounts[0]

        up_to_pattern = re.compile(
            r"^Gifts with a value of up to\s+(NGN|USD)\s*([\d,]+)\s+"
            r"may be accepted without declaration\.?$",
            re.IGNORECASE,
        )
        above_pattern = re.compile(
            r"^Gifts above\s+(NGN|USD)\s*([\d,]+)\s+must be declared to\s+"
            r"(.+?)\s+within\s+(\d+)\s+working days",
            re.IGNORECASE,
        )
        up_to_statement: Statement | None = None
        above_statement: Statement | None = None
        up_to_threshold = Decimal(0)
        above_threshold = Decimal(0)
        deadline_days = 0
        declare_to = ""
        for _, statement in self._all_statements():
            up_match = up_to_pattern.match(statement.plain_text)
            if up_match and up_match.group(1).upper() == currency:
                up_to_statement = statement
                up_to_threshold = Decimal(up_match.group(2).replace(",", ""))
                continue
            above_match = above_pattern.match(statement.plain_text)
            if above_match and above_match.group(1).upper() == currency:
                above_statement = statement
                above_threshold = Decimal(above_match.group(2).replace(",", ""))
                declare_to = above_match.group(3).strip()
                deadline_days = int(above_match.group(4))

        if up_to_statement is None or above_statement is None:
            return None

        decision_statement: Statement | None = None
        for statement in self._statements_for(
            self._section_from_statement(above_statement)
        ):
            if statement.plain_text.lower().startswith("compliance decides"):
                decision_statement = statement
                break

        amount_text = _format_amount(currency, amount)
        threshold_text = _format_amount(currency, above_threshold)
        if amount <= up_to_threshold:
            answer_text = (
                f"A gift worth {amount_text} is within the "
                f"{_format_amount(currency, up_to_threshold)} value that may be "
                f"accepted without declaration."
            )
            citations = [
                Citation(
                    doc_id=up_to_statement.doc_id,
                    section=up_to_statement.section,
                    quote=up_to_statement.raw_text,
                )
            ]
        else:
            answer_text = (
                f"A gift worth {amount_text} is above the {threshold_text} value "
                f"that may be accepted without declaration, so it must be declared "
                f"to {declare_to} within {deadline_days} working days."
            )
            citations = [
                Citation(
                    doc_id=up_to_statement.doc_id,
                    section=up_to_statement.section,
                    quote=up_to_statement.raw_text,
                ),
                Citation(
                    doc_id=above_statement.doc_id,
                    section=above_statement.section,
                    quote=above_statement.raw_text,
                ),
            ]

        if amount > up_to_threshold and decision_statement is not None:
            answer_text = f"{answer_text} {decision_statement.plain_text}"
            citations.append(
                Citation(
                    doc_id=decision_statement.doc_id,
                    section=decision_statement.section,
                    quote=decision_statement.raw_text,
                )
            )

        return AnswerResult(
            answered=True,
            answer=answer_text,
            citations=tuple(citations),
        )

    def _section_from_statement(self, statement: Statement) -> PolicySection:
        section = self.corpus.get_section(statement.doc_id, statement.section)
        if section is None:
            raise CitationVerificationError(
                f"Section not found: {statement.doc_id} §{statement.section}"
            )
        return section

    # ------------------------------------------------------------------
    # Final checks
    # ------------------------------------------------------------------
    def _refusal(self) -> AnswerResult:
        return AnswerResult(answered=False, answer=REFUSAL_ANSWER, citations=())

    def _finalize(self, result: AnswerResult) -> AnswerResult:
        if not result.answered:
            if result.citations:
                raise CitationVerificationError(
                    "A refusal must not include citations"
                )
            return self._refusal()
        if not result.citations:
            raise CitationVerificationError(
                "An answered response must include at least one citation"
            )
        for citation in result.citations:
            self._verify_citation(citation)
        return result

    def _verify_citation(self, citation: Citation) -> None:
        document = self.corpus.get_document(citation.doc_id)
        if document is None:
            raise CitationVerificationError(
                f"Unknown citation document: {citation.doc_id}"
            )
        section = self.corpus.get_section(citation.doc_id, citation.section)
        if section is None:
            raise CitationVerificationError(
                f"Unknown citation section: {citation.doc_id} §{citation.section}"
            )
        if not citation.quote or citation.quote not in document.raw_text:
            raise CitationVerificationError(
                f"Quote not found in source document: {citation.doc_id}"
            )
        if citation.quote not in section.body:
            raise CitationVerificationError(
                f"Quote not found in cited section: {citation.doc_id} §{citation.section}"
            )
