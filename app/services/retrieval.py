"""Deterministic keyword retrieval over policy sections.

A lightweight BM25 index ranks numbered policy sections. Query synonyms and
light stemming handle common paraphrases. A coverage check decides whether
the retrieved evidence is strong enough to answer a question at all.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from app.services.ingestion import PolicyCorpus, PolicySection
from app.services.text import (
    STOPWORDS,
    expand_query_weights,
    salient_query_tokens,
    stem,
    tokenize,
)


@dataclass(frozen=True)
class RetrievalHit:
    """A ranked policy section returned by the retrieval engine."""

    section: PolicySection
    score: float
    matched_terms: tuple[str, ...]

    @property
    def doc_id(self) -> str:
        return self.section.doc_id

    @property
    def section_number(self) -> str:
        return self.section.section


@dataclass(frozen=True)
class RetrievalResult:
    """Retrieval outcome for one question."""

    question: str
    query_tokens: tuple[str, ...]
    hits: tuple[RetrievalHit, ...]
    coverage: float
    supported: bool


@dataclass(frozen=True)
class _IndexedSection:
    section: PolicySection
    term_frequencies: Counter[str]
    length: int
    token_set: frozenset[str]
    sequence: tuple[str, ...]


class RetrievalEngine:
    """BM25 retrieval over the sections of a policy corpus."""

    def __init__(
        self,
        corpus: PolicyCorpus,
        *,
        top_k: int = 12,
        min_coverage: float = 0.7,
        min_score: float = 1.0,
        relative_score_cutoff: float = 0.15,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self.corpus = corpus
        self.top_k = top_k
        self.min_coverage = min_coverage
        self.min_score = min_score
        self.relative_score_cutoff = relative_score_cutoff
        self.k1 = k1
        self.b = b
        self._index = [self._index_section(section) for section in corpus.sections]
        self._doc_frequencies = self._compute_doc_frequencies()
        self._average_length = (
            sum(item.length for item in self._index) / len(self._index)
            if self._index
            else 0.0
        )

    def _index_section(self, section: PolicySection) -> _IndexedSection:
        # Rank with the section body and heading. The document title is kept
        # for evidence coverage only: repeating it in every section would blur
        # the difference between sections of the same policy.
        body_tokens: list[str] = []
        sequence: list[str] = []
        for line in section.body.splitlines():
            line = line.strip().lstrip("-* ").strip()
            if not line:
                continue
            for sentence in re.split(r"(?<=[.!?])\s+", line):
                sentence_tokens = [
                    stem(token)
                    for token in tokenize(sentence)
                    if token not in STOPWORDS
                ]
                body_tokens.extend(sentence_tokens)
                sequence.extend(sentence_tokens)
                # Boundary marker prevents phrase matches across sentences.
                sequence.append("|")
        heading_tokens = [
            stem(token)
            for token in tokenize(section.heading)
            if token not in STOPWORDS
        ]
        ranking_tokens = body_tokens + heading_tokens
        title_tokens = [
            stem(token)
            for token in tokenize(section.doc_title)
            if token not in STOPWORDS
        ]
        sequence.append("|")
        sequence.extend(heading_tokens)
        return _IndexedSection(
            section=section,
            term_frequencies=Counter(ranking_tokens),
            length=len(ranking_tokens),
            token_set=frozenset(ranking_tokens) | frozenset(title_tokens),
            sequence=tuple(sequence),
        )

    def _compute_doc_frequencies(self) -> Counter[str]:
        frequencies: Counter[str] = Counter()
        for item in self._index:
            frequencies.update(item.token_set)
        return frequencies

    def _idf(self, term: str) -> float:
        total = len(self._index)
        df = self._doc_frequencies.get(term, 0)
        return math.log(1.0 + (total - df + 0.5) / (df + 0.5))

    def term_idf(self, term: str) -> float:
        """Expose the corpus IDF for a stemmed term."""
        return self._idf(term)

    def _score_section(
        self,
        item: _IndexedSection,
        weights: dict[str, float],
        phrase_pairs: tuple[tuple[str, str], ...] = (),
    ) -> float:
        if not self._index or self._average_length == 0:
            return 0.0
        score = 0.0
        norm = self.k1 * (
            1.0 - self.b + self.b * (item.length / self._average_length)
        )
        for term, weight in weights.items():
            tf = item.term_frequencies.get(term, 0)
            if tf == 0:
                continue
            numerator = tf * (self.k1 + 1.0)
            score += weight * self._idf(term) * (numerator / (tf + norm))
        if phrase_pairs and item.sequence:
            adjacent = set(zip(item.sequence, item.sequence[1:]))
            for first, second in phrase_pairs:
                if (first, second) in adjacent:
                    score += 0.75 * (self._idf(first) + self._idf(second))
        return score

    def query_terms(self, question: str) -> tuple[str, ...]:
        """Return the meaningful, non-stopword tokens of a question."""
        return tuple(salient_query_tokens(question))

    def search(self, question: str, *, top_k: int | None = None) -> RetrievalResult:
        """Retrieve and rank relevant policy sections for *question*."""
        query_tokens = self.query_terms(question)
        weights = expand_query_weights(question)
        limit = self.top_k if top_k is None else max(1, top_k)

        if not query_tokens or not weights:
            return RetrievalResult(
                question=question,
                query_tokens=query_tokens,
                hits=(),
                coverage=0.0,
                supported=False,
            )

        stemmed_terms: list[str] = []
        for token in query_tokens:
            base = stem(token)
            if base not in stemmed_terms:
                stemmed_terms.append(base)
        phrase_pairs = tuple(
            (first, second)
            for first, second in zip(stemmed_terms, stemmed_terms[1:])
            if first != second
        )

        scored: list[tuple[float, _IndexedSection]] = []
        for item in self._index:
            score = self._score_section(item, weights, phrase_pairs)
            if score > 0:
                scored.append((score, item))
        scored.sort(key=lambda pair: (-pair[0], pair[1].section.doc_id, pair[1].section.section))

        if not scored:
            return RetrievalResult(
                question=question,
                query_tokens=query_tokens,
                hits=(),
                coverage=0.0,
                supported=False,
            )

        top_score = scored[0][0]
        cutoff = top_score * self.relative_score_cutoff
        selected = [
            (score, item)
            for score, item in scored
            if score >= cutoff
        ][:limit]

        union_tokens: set[str] = set()
        hits: list[RetrievalHit] = []
        for score, item in selected:
            union_tokens.update(item.token_set)
            matched = tuple(
                token
                for token in self._expand_query_token_set(query_tokens)
                if token in item.token_set
            )
            hits.append(
                RetrievalHit(
                    section=item.section,
                    score=score,
                    matched_terms=matched,
                )
            )

        coverage = self._compute_coverage(query_tokens, union_tokens)
        supported = (
            coverage >= self.min_coverage
            and top_score >= self.min_score
            and bool(hits)
        )

        return RetrievalResult(
            question=question,
            query_tokens=query_tokens,
            hits=tuple(hits),
            coverage=coverage,
            supported=supported,
        )

    @staticmethod
    def _expand_query_token_set(query_tokens: tuple[str, ...]) -> set[str]:
        from app.services.text import all_expansion_stems

        expanded: set[str] = set()
        for token in query_tokens:
            expanded.update(all_expansion_stems(token))
        return expanded

    @staticmethod
    @staticmethod
    def _compute_coverage(
        query_tokens: tuple[str, ...], document_tokens: set[str]
    ) -> float:
        if not query_tokens:
            return 0.0
        covered = 0
        for token in query_tokens:
            if RetrievalEngine._expand_query_token_set((token,)) & document_tokens:
                covered += 1
        return covered / len(query_tokens)

    def get_section(self, doc_id: str, section: str) -> PolicySection | None:
        """Return one parsed section from the indexed corpus."""
        return self.corpus.get_section(doc_id, section)
