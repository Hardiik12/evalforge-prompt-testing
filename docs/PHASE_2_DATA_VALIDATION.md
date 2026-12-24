# EvalForge Project 04 — Phase 2: Data Validation & Prompt Compatibility

**Repository:** `evalforge-prompt-testing`  
**Milestone:** Phase 2 — Test Case Registry & Immutable Dataset Snapshots  
**Date:** November 2026  
**Status:** Approved & Implemented  

---

## 1. Executive Summary

This document specifies the validation rules, security checks, and prompt compatibility protocols governing test cases, test suites, and immutable dataset snapshots. 

In keeping with EvalForge governance standards, validation ensures that data entering the registry is structurally sound, credential-free, contract-compatible with versioned prompts, and scientifically transparent.

---

## 2. Validation Rules Catalog

| Rule ID | Domain | Validation Condition | Enforcement Boundary | Failure Response |
|:---|:---|:---|:---|:---|
| **V01** | Test Case | `name` must be non-empty string (1–255 chars) | Pydantic Schema | HTTP 422 `RequestValidationError` |
| **V02** | Test Case | `input_variables` must be a valid JSON object | Schema & Database | HTTP 422 `RequestValidationError` |
| **V03** | Test Case | Input variables must NOT contain API keys, passwords, or secrets | `validate_test_case_secrets` | HTTP 422 `SECRET_DETECTED_IN_INPUT` |
| **V04** | Suite Membership | Same `case_id` cannot be added twice to a suite | Database Unique Constraint & Service | HTTP 409 `DUPLICATE_SUITE_MEMBERSHIP` |
| **V05** | Suite Ordering | Reorder list must match existing member case IDs exactly | Service Layer | HTTP 422 `TEST_CASE_VALIDATION_ERROR` |
| **V06** | Suite Snapshot | Test suite must contain at least 1 test case | Service Layer | HTTP 422 `EMPTY_SUITE_SNAPSHOT` |
| **V07** | Prompt Compatibility | Test cases must supply all required variables of target prompt version | `validate_suite` | Flagged in `errors` / HTTP 422 |
| **V08** | Type Safety | Variable values must match prompt declared types (`string`, `number`, `boolean`, `json`) | `validate_suite` | Flagged in `errors` / HTTP 422 |
| **V09** | Expected Outcomes | Test cases with empty expected outcomes trigger a validation warning | `validate_suite` | Flagged in `warnings` |
| **V10** | Immutability | Published snapshots cannot be modified or deleted | DB Triggers & ORM | HTTP 409 `SUITE_IMMUTABILITY_VIOLATION` |

---

## 3. Credential & Secret Detection

To prevent accidental leak of sensitive production credentials into evaluation benchmarks, test case inputs are automatically scanned for:
1. **OpenAI API Keys:** `sk-[a-zA-Z0-9]{20,}`
2. **Anthropic API Keys:** `sk-ant-[a-zA-Z0-9]{20,}`
3. **Bearer Authorization Tokens:** `Bearer\s+[a-zA-Z0-9_\-\.]{20,}`
4. **RSA / EC Private Key Headers:** `-----BEGIN [A-Z ]*PRIVATE KEY-----`
5. **GitHub Personal Tokens:** `gh[pousr]_[a-zA-Z0-9]{36,}`
6. **AWS Access Key IDs:** `(?:A3T[A-Z0-9]|AKIA|AGPA|AIDA|AROA|AIPA|ANPA|ANVA|ASIA)[A-Z0-9]{16}`
7. **Suspicious Credential Keys:** Keys like `password`, `secret`, `api_key` with non-placeholder values of length >= 8.

*Safe Placeholders:* Values containing `dummy`, `test`, `fake`, `placeholder`, `example`, or `sample` are explicitly permitted for testing scenarios.

---

## 4. Prompt Version Contract Compatibility

A `TestSuite` may be configured as:
- **Prompt-Independent:** Generic evaluation suite with no assigned `prompt_family_id` or `prompt_version_id`.
- **Prompt-Version-Specific:** Explicitly coupled to a specific `PromptVersion` or the latest published version of a `PromptFamily`.

### Compatibility Evaluation Process:
When `validate_suite(suite_id)` is invoked:
1. It inspects the target prompt version's `variable_definitions`.
2. It verifies that every required variable (without default) is provided in each member test case's `input_variables`.
3. It validates that provided values conform strictly to the declared `VariableType` (`string`, `number`, `boolean`, `json`).
4. If a test case provides variables not declared in the prompt version, a warning or contract mismatch is reported.
5. **Prompt Immutability Preservation:** A published `PromptVersion` is **never** modified to accommodate a test case. Compatibility mismatches must be resolved by updating the test case or authoring a new prompt version.

---

## 5. Statistical & Scientific Safeguards

In compliance with ML evaluation integrity standards:
1. **Distinct Dataset Metrics:** The framework reports:
   - Total test-case count.
   - Unique test-case count across suites.
   - Suite membership count.
   - Snapshot frozen case count.
   - Cryptographic dataset fingerprint (`DATASET_V1:`).
   - Associated prompt version and historical fingerprint.
2. **Explicit Scientific Disclaimers:**
   - Registering a test case or publishing a snapshot in Project 04 does **not** prove that the dataset is representative, balanced, statistically powered, or scientifically validated.
   - The framework records metadata for provenance and future human annotations, but does not simulate or claim human validation without actual independent review intake.

