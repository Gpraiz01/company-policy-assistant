"""Load and parse Markdown policy documents into numbered sections."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

TITLE_PATTERN = re.compile(r"^#\s+(.+?)\s*$")
SECTION_PATTERN = re.compile(r"^##\s+(\d+)\.\s+(.+?)\s*$")
ANY_SECTION_HEADING_PATTERN = re.compile(r"^##\s+")


class PolicyIngestionError(Exception):
    """Raised when the policy directory cannot be used at all."""


class PolicyDocumentError(Exception):
    """Raised when one policy document is malformed or unreadable."""


@dataclass(frozen=True)
class PolicySection:
    """One numbered top-level section of a policy document."""

    doc_id: str
    doc_title: str
    section: str
    heading: str
    body: str


@dataclass(frozen=True)
class PolicyDocument:
    """A loaded policy document with its raw text and parsed sections."""

    doc_id: str
    title: str
    path: Path
    raw_text: str
    sections: tuple[PolicySection, ...]


@dataclass(frozen=True)
class IngestionError:
    """A non-fatal problem found while ingesting one policy file."""

    path: str
    message: str


@dataclass(frozen=True)
class PolicyCorpus:
    """All loaded policy documents and any per-file ingestion errors."""

    documents: tuple[PolicyDocument, ...]
    errors: tuple[IngestionError, ...] = ()

    @property
    def sections(self) -> tuple[PolicySection, ...]:
        return tuple(section for doc in self.documents for section in doc.sections)

    def get_document(self, doc_id: str) -> PolicyDocument | None:
        for document in self.documents:
            if document.doc_id == doc_id:
                return document
        return None

    def get_section(self, doc_id: str, section: str) -> PolicySection | None:
        for item in self.sections:
            if item.doc_id == doc_id and item.section == section:
                return item
        return None


class PolicyLoader:
    """Read Markdown policy files and extract numbered sections.

    The loader preserves the exact source text of every section body. It keeps
    the raw text on each document so citations can be checked verbatim.
    """

    def load_directory(self, directory: str | Path) -> PolicyCorpus:
        """Load every Markdown file in *directory*.

        Raises:
            PolicyIngestionError: the directory is missing, is not a directory,
                contains no Markdown files, or no document could be parsed.
        """
        base_path = Path(directory)
        if not base_path.exists():
            raise PolicyIngestionError(f"Policy directory not found: {base_path}")
        if not base_path.is_dir():
            raise PolicyIngestionError(f"Policy path is not a directory: {base_path}")

        markdown_files = sorted(
            path
            for path in base_path.iterdir()
            if path.is_file() and path.suffix.lower() == ".md"
        )
        if not markdown_files:
            raise PolicyIngestionError(
                f"No Markdown policy documents found in: {base_path}"
            )

        documents: list[PolicyDocument] = []
        errors: list[IngestionError] = []
        seen_doc_ids: set[str] = set()

        for path in markdown_files:
            try:
                document = self.load_file(path)
                if document.doc_id in seen_doc_ids:
                    raise PolicyDocumentError(
                        f"Duplicate document ID: {document.doc_id}"
                    )
                seen_doc_ids.add(document.doc_id)
                documents.append(document)
            except (PolicyDocumentError, OSError, UnicodeError) as exc:
                message = str(exc)
                errors.append(IngestionError(path=str(path), message=message))
                logger.error("Failed to ingest policy file %s: %s", path, message)

        if not documents:
            details = "; ".join(f"{err.path}: {err.message}" for err in errors)
            raise PolicyIngestionError(
                f"No policy documents could be ingested from {base_path}: {details}"
            )

        logger.info(
            "Loaded %d policy documents (%d sections, %d errors) from %s",
            len(documents),
            sum(len(doc.sections) for doc in documents),
            len(errors),
            base_path,
        )
        return PolicyCorpus(documents=tuple(documents), errors=tuple(errors))

    def load_file(self, path: str | Path) -> PolicyDocument:
        """Parse one Markdown policy file.

        Raises:
            PolicyDocumentError: the file is empty or malformed.
            OSError: the file cannot be read.
            UnicodeError: the file is not valid UTF-8.
        """
        file_path = Path(path)
        raw_text = file_path.read_text(encoding="utf-8-sig")
        doc_id = file_path.stem

        if not raw_text.strip():
            raise PolicyDocumentError("Document is empty")

        title = self._extract_title(raw_text)
        if title is None:
            raise PolicyDocumentError(
                "Missing top-level title (expected a line such as '# Policy Title')"
            )

        sections = self._extract_sections(raw_text, doc_id, title)
        if not sections:
            raise PolicyDocumentError(
                "No numbered sections found (expected headings such as '## 1. Purpose')"
            )

        return PolicyDocument(
            doc_id=doc_id,
            title=title,
            path=file_path,
            raw_text=raw_text,
            sections=tuple(sections),
        )

    @staticmethod
    def _extract_title(raw_text: str) -> str | None:
        for line in raw_text.splitlines():
            match = TITLE_PATTERN.match(line)
            if match:
                return match.group(1).strip()
        return None

    @staticmethod
    def _extract_sections(
        raw_text: str, doc_id: str, doc_title: str
    ) -> list[PolicySection]:
        lines = raw_text.splitlines()
        sections: list[PolicySection] = []
        seen_numbers: set[str] = set()

        headers: list[tuple[int, str, str]] = []
        for index, line in enumerate(lines):
            match = SECTION_PATTERN.match(line)
            if match:
                headers.append((index, match.group(1), match.group(2).strip()))

        for position, (start_index, number, heading) in enumerate(headers):
            if number in seen_numbers:
                raise PolicyDocumentError(f"Duplicate section number: {number}")
            seen_numbers.add(number)

            end_index = len(lines)
            for next_index in range(start_index + 1, len(lines)):
                if ANY_SECTION_HEADING_PATTERN.match(lines[next_index]):
                    end_index = next_index
                    break

            body = "\n".join(lines[start_index + 1 : end_index]).strip()
            sections.append(
                PolicySection(
                    doc_id=doc_id,
                    doc_title=doc_title,
                    section=number,
                    heading=heading,
                    body=body,
                )
            )

        return sections


def load_policies(directory: str | Path) -> PolicyCorpus:
    """Convenience wrapper around :class:`PolicyLoader`."""
    return PolicyLoader().load_directory(directory)
