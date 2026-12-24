"""Unit tests and test vectors for DATASET_V1 canonicalization and fingerprinting."""

import unicodedata

import pytest

from app.services.dataset_fingerprint_service import compute_dataset_fingerprint


def test_dataset_fingerprint_prefix_and_determinism():
    """Verify DATASET_V1 prefix and deterministic hash computation."""
    cases = [
        {
            "name": "Case 1",
            "input_variables": {"query": "hello"},
            "expected_outcomes": {"contains": "world"},
            "tags": ["smoke"],
        }
    ]
    fp1 = compute_dataset_fingerprint("Suite Alpha", cases, dataset_version=1)
    fp2 = compute_dataset_fingerprint("Suite Alpha", cases, dataset_version=1)

    assert fp1.startswith("DATASET_V1:")
    assert fp1 == fp2


def test_dataset_fingerprint_changes_on_input_variable_mutation():
    """Verify altering an input variable alters the fingerprint."""
    c1 = [{"name": "C", "input_variables": {"v": 1}, "expected_outcomes": {}}]
    c2 = [{"name": "C", "input_variables": {"v": 2}, "expected_outcomes": {}}]

    assert compute_dataset_fingerprint("S", c1, 1) != compute_dataset_fingerprint("S", c2, 1)


def test_dataset_fingerprint_changes_on_expected_outcomes_mutation():
    """Verify altering expected outcomes alters the fingerprint."""
    c1 = [{"name": "C", "input_variables": {}, "expected_outcomes": {"target": "A"}}]
    c2 = [{"name": "C", "input_variables": {}, "expected_outcomes": {"target": "B"}}]

    assert compute_dataset_fingerprint("S", c1, 1) != compute_dataset_fingerprint("S", c2, 1)


def test_dataset_fingerprint_sensitive_to_case_sequence():
    """Verify swapping the order of member test cases produces a distinct fingerprint."""
    case_a = {"name": "A", "input_variables": {"x": 1}, "expected_outcomes": {}}
    case_b = {"name": "B", "input_variables": {"x": 2}, "expected_outcomes": {}}

    seq_1 = [case_a, case_b]
    seq_2 = [case_b, case_a]

    fp_seq1 = compute_dataset_fingerprint("Suite Order", seq_1, 1)
    fp_seq2 = compute_dataset_fingerprint("Suite Order", seq_2, 1)

    assert fp_seq1 != fp_seq2, "Different case sequences must produce distinct dataset fingerprints"


def test_dataset_fingerprint_unicode_nfc_normalization():
    """Verify composed (NFC) and decomposed (NFD) strings produce identical fingerprints."""
    nfc_text = unicodedata.normalize("NFC", "café naïve")
    nfd_text = unicodedata.normalize("NFD", "café naïve")

    case_nfc = [{"name": nfc_text, "input_variables": {"text": nfc_text}, "expected_outcomes": {}}]
    case_nfd = [{"name": nfd_text, "input_variables": {"text": nfd_text}, "expected_outcomes": {}}]

    fp_nfc = compute_dataset_fingerprint("Suite NFC", case_nfc, 1)
    fp_nfd = compute_dataset_fingerprint("Suite NFC", case_nfd, 1)

    assert fp_nfc == fp_nfd


def test_dataset_fingerprint_tag_order_invariance():
    """Verify reordering tags within a test case preserves the fingerprint."""
    c1 = [{"name": "C", "input_variables": {}, "expected_outcomes": {}, "tags": ["beta", "alpha"]}]
    c2 = [{"name": "C", "input_variables": {}, "expected_outcomes": {}, "tags": ["alpha", "beta"]}]

    assert compute_dataset_fingerprint("S", c1, 1) == compute_dataset_fingerprint("S", c2, 1)


def test_dataset_fingerprint_ignores_database_ids():
    """Verify administrative database primary keys (case_id, suite_id) do not affect fingerprint."""
    c1 = [
        {"name": "C", "case_id": "tc_00000001", "suite_id": "ts_111", "input_variables": {"x": 10}}
    ]
    c2 = [
        {"name": "C", "case_id": "tc_99999999", "suite_id": "ts_222", "input_variables": {"x": 10}}
    ]

    assert compute_dataset_fingerprint("Suite", c1, 1) == compute_dataset_fingerprint(
        "Suite", c2, 1
    )


def test_dataset_fingerprint_version_validation():
    """Verify requesting an unsupported dataset fingerprint version raises ValueError."""
    with pytest.raises(ValueError, match="Unsupported dataset fingerprint version"):
        compute_dataset_fingerprint("Suite", [], 1, version="V99")
