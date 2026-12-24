"""Canonical dataset fingerprinting and provenance service for Test Suites and Immutable Snapshots."""

import hashlib
import json
from typing import Any

from app.services.fingerprint_service import normalize_line_endings, normalize_unicode_nfc


def build_canonical_case_payload(
    case: dict[str, Any],
    order_index: int,
    include_metadata: bool = False,
) -> dict[str, Any]:
    """Build a deterministic, canonical representation of an individual test case."""
    name = str(case.get("name", "")).strip()
    desc = case.get("description")
    desc_clean = normalize_unicode_nfc(normalize_line_endings(str(desc))) if desc else None
    cat = case.get("category")
    cat_clean = normalize_unicode_nfc(str(cat)).strip() if cat else None

    # Tags: deduplicated and sorted lexicographically
    tags = case.get("tags") or []
    cleaned_tags = sorted({normalize_unicode_nfc(str(t)).strip() for t in tags})

    # Input variables: recursively NFC normalized
    input_vars = case.get("input_variables") or {}
    cleaned_input_vars = normalize_unicode_nfc(input_vars)

    # Expected outcomes: recursively NFC normalized
    outcomes = case.get("expected_outcomes") or {}
    cleaned_outcomes = normalize_unicode_nfc(outcomes)

    payload: dict[str, Any] = {
        "category": cat_clean,
        "description": desc_clean,
        "expected_outcomes": cleaned_outcomes,
        "input_variables": cleaned_input_vars,
        "name": normalize_unicode_nfc(name),
        "order_index": order_index,
        "tags": cleaned_tags,
    }

    if include_metadata:
        raw_meta = case.get("metadata") or case.get("test_metadata") or {}
        payload["metadata"] = normalize_unicode_nfc(raw_meta) if raw_meta else None

    return payload


def build_canonical_dataset_payload(
    suite_name: str,
    ordered_cases: list[dict[str, Any]],
    dataset_version: int,
) -> dict[str, Any]:
    """Build legacy DATASET_V1 canonical payload (includes container suite_name and version)."""
    canonical_cases = []
    for idx, case_data in enumerate(ordered_cases):
        canonical_cases.append(
            build_canonical_case_payload(case_data, order_index=idx, include_metadata=False)
        )

    return {
        "cases": canonical_cases,
        "dataset_version": dataset_version,
        "suite_name": normalize_unicode_nfc(suite_name.strip()),
    }


def build_canonical_dataset_v2_payload(
    ordered_cases: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build modern DATASET_V2 canonical payload.

    DATASET_V2 strictly isolates evaluation-relevant content (inputs, outcomes,
    sequence, tags, category, evaluation metadata) from container/provenance details
    such as suite names, snapshot versions, and timestamps.
    """
    canonical_cases = []
    for idx, case_data in enumerate(ordered_cases):
        canonical_cases.append(
            build_canonical_case_payload(case_data, order_index=idx, include_metadata=True)
        )

    return {
        "cases": canonical_cases,
    }


def compute_container_metadata_hash(
    suite_name: str,
    suite_description: str | None = None,
    tags: list[str] | None = None,
    prompt_family_id: str | None = None,
    prompt_version_id: str | None = None,
) -> str:
    """Compute deterministic SHA-256 hash of container-level suite metadata."""
    cleaned_tags = sorted({normalize_unicode_nfc(str(t)).strip() for t in (tags or [])})
    payload = {
        "prompt_family_id": prompt_family_id,
        "prompt_version_id": prompt_version_id,
        "suite_description": normalize_unicode_nfc(normalize_line_endings(str(suite_description)))
        if suite_description
        else None,
        "suite_name": normalize_unicode_nfc(suite_name.strip()),
        "tags": cleaned_tags,
    }
    canonical_json = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def compute_dataset_fingerprint(
    suite_name: str = "",
    ordered_cases: list[dict[str, Any]] | None = None,
    dataset_version: int = 1,
    version: str = "V1",
) -> str:
    """Calculate deterministic SHA-256 fingerprint for a dataset using DATASET_V1: or DATASET_V2:.

    - V1: Combines suite_name, dataset_version, and cases (excluding metadata).
    - V2: Pure evaluation content fingerprint of cases (including evaluation metadata, sequence).
    """
    if ordered_cases is None:
        ordered_cases = []

    v_norm = version.upper().removeprefix("DATASET_")
    if v_norm == "V1":
        payload = build_canonical_dataset_payload(
            suite_name=suite_name,
            ordered_cases=ordered_cases,
            dataset_version=dataset_version,
        )
        canonical_json = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        digest = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
        return f"DATASET_V1:{digest}"

    elif v_norm == "V2":
        payload = build_canonical_dataset_v2_payload(
            ordered_cases=ordered_cases,
        )
        canonical_json = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        digest = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
        return f"DATASET_V2:{digest}"

    else:
        raise ValueError(
            f"Unsupported dataset fingerprint version: '{version}'. Supported versions: 'V1', 'V2'"
        )
