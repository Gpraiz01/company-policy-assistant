"""Tests for Markdown policy document ingestion."""

from pathlib import Path

import pytest

from app.services.ingestion import (
    PolicyDocumentError,
    PolicyIngestionError,
    PolicyLoader,
    load_policies,
)

EXPECTED_DOC_IDS = {
    "01_annual_leave_policy",
    "02_sick_leave_policy",
    "03_remote_and_hybrid_work_policy",
    "04_business_travel_policy",
    "05_expense_reimbursement_policy",
    "06_it_equipment_and_security_policy",
    "07_learning_and_development_policy",
    "08_parental_leave_policy",
    "09_code_of_conduct_gifts_policy",
    "10_working_hours_and_overtime_policy",
}

POLICY_DIR = Path("data/policies")


@pytest.fixture(scope="module")
def corpus():
    return load_policies(POLICY_DIR)


def test_loads_all_supplied_policy_documents(corpus):
    doc_ids = {doc.doc_id for doc in corpus.documents}
    assert doc_ids == EXPECTED_DOC_IDS
    assert len(corpus.documents) == 10
    assert corpus.errors == ()


def test_document_ids_come_from_filenames(corpus):
    annual = corpus.get_document("01_annual_leave_policy")
    assert annual is not None
    assert annual.title == "Annual Leave Policy"


def test_extracts_numbered_sections_with_exact_body(corpus):
    section = corpus.get_section("01_annual_leave_policy", "3")
    assert section is not None
    assert section.heading == "Entitlement"
    assert (
        "- Full-time employees receive **20 working days** of paid annual leave per "
        "calendar year after completing probation." in section.body
    )
    # The section body is an exact excerpt of the source document.
    annual = corpus.get_document("01_annual_leave_policy")
    assert annual is not None
    assert section.body in annual.raw_text


def test_sections_do_not_include_next_heading(corpus):
    section = corpus.get_section("01_annual_leave_policy", "3")
    assert section is not None
    assert "## 4." not in section.body
    assert "Requesting leave" not in section.body


def test_multiline_section_body_is_preserved(corpus):
    section = corpus.get_section("04_business_travel_policy", "2")
    assert section is not None
    assert "Domestic travel must be requested at least **7 days**" in section.body
    assert "International travel must be requested at least **21 days**" in section.body
    assert "Late requests may be refused or may need Director approval." in section.body


def write_policy(directory: Path, name: str, content: str) -> Path:
    path = directory / name
    path.write_text(content, encoding="utf-8")
    return path


def test_missing_directory_raises_clear_error(tmp_path):
    with pytest.raises(PolicyIngestionError, match="not found"):
        load_policies(tmp_path / "does_not_exist")


def test_path_that_is_not_directory_raises(tmp_path):
    file_path = tmp_path / "not_a_dir.txt"
    file_path.write_text("x", encoding="utf-8")
    with pytest.raises(PolicyIngestionError, match="not a directory"):
        load_policies(file_path)


def test_empty_directory_raises_clear_error(tmp_path):
    with pytest.raises(PolicyIngestionError, match="No Markdown policy"):
        load_policies(tmp_path)


def test_loads_valid_documents_and_reports_malformed_ones(tmp_path):
    write_policy(
        tmp_path,
        "01_valid.md",
        "# Valid Policy\n\n## 1. First\n\nSome text.\n\n## 2. Second\n\nMore text.\n",
    )
    write_policy(tmp_path, "02_empty.md", "")
    write_policy(tmp_path, "03_no_title.md", "## 1. First\n\nText.\n")
    write_policy(tmp_path, "04_no_sections.md", "# Untitled Policy\n\nJust prose.\n")

    corpus = PolicyLoader().load_directory(tmp_path)

    assert [doc.doc_id for doc in corpus.documents] == ["01_valid"]
    error_paths = {Path(error.path).name for error in corpus.errors}
    assert error_paths == {"02_empty.md", "03_no_title.md", "04_no_sections.md"}


def test_all_malformed_documents_raise_ingestion_error(tmp_path):
    write_policy(tmp_path, "01_bad.md", "# No Sections Here\n\nText.\n")
    with pytest.raises(PolicyIngestionError, match="No policy documents could be ingested"):
        load_policies(tmp_path)


def test_duplicate_section_number_is_rejected(tmp_path):
    path = write_policy(
        tmp_path,
        "01_dup.md",
        "# Dup Policy\n\n## 1. One\n\nA.\n\n## 1. Again\n\nB.\n",
    )
    with pytest.raises(PolicyDocumentError, match="Duplicate section number"):
        PolicyLoader().load_file(path)


def test_invalid_utf8_file_is_reported_not_crashed(tmp_path):
    (tmp_path / "01_bad.md").write_bytes(b"# Bad\n\n## 1. One\n\n\xff\xfe\n")
    write_policy(
        tmp_path,
        "02_good.md",
        "# Good\n\n## 1. One\n\nGood text.\n",
    )

    corpus = load_policies(tmp_path)
    assert [doc.doc_id for doc in corpus.documents] == ["02_good"]
    assert len(corpus.errors) == 1
    assert "01_bad.md" in corpus.errors[0].path


def test_non_markdown_files_are_ignored(tmp_path):
    write_policy(tmp_path, "01_good.md", "# Good\n\n## 1. One\n\nText.\n")
    (tmp_path / ".gitkeep").write_text("", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("ignore me", encoding="utf-8")

    corpus = load_policies(tmp_path)
    assert [doc.doc_id for doc in corpus.documents] == ["01_good"]
    assert corpus.errors == ()


def test_subsections_stay_in_parent_body(tmp_path):
    write_policy(
        tmp_path,
        "01_sub.md",
        "# Policy\n\n## 1. Main\n\nIntro.\n\n### 1.1 Detail\n\nMore detail.\n\n## 2. Next\n\nEnd.\n",
    )
    corpus = load_policies(tmp_path)
    main = corpus.get_section("01_sub", "1")
    assert main is not None
    assert "### 1.1 Detail" in main.body
    assert "## 2." not in main.body


def test_loader_logs_no_policy_text(caplog, tmp_path):
    write_policy(tmp_path, "01_bad.md", "not a policy")
    with caplog.at_level("ERROR"):
        with pytest.raises(PolicyIngestionError):
            load_policies(tmp_path)
    assert "not a policy" not in caplog.text
