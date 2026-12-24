# EvalForge Project 04 — Phase 2: Data Model Specification

**Repository:** `evalforge-prompt-testing`  
**Milestone:** Phase 2 — Test Case Registry & Immutable Dataset Snapshots  
**Date:** November 2026  
**Status:** Approved & Implemented  

---

## 1. Executive Summary

Phase 2 establishes the data model for evaluation test cases, test suites, ordered suite membership, and permanently immutable dataset snapshots. 

The data model maintains strict separation between **authoring entities** (which are mutable during drafting) and **evaluation snapshots** (which are frozen, content-addressed, and protected against direct SQL modification).

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    PromptFamily ||--o{ PromptVersion : "contains"
    PromptFamily ||--o{ TestSuite : "optional scope"
    PromptVersion ||--o{ TestSuite : "optional contract"
    
    TestSuite ||--o{ TestSuiteCase : "ordered membership"
    TestCase ||--o{ TestSuiteCase : "included in"
    
    TestSuite ||--o{ SuiteSnapshot : "snapshots"

    TestCase {
        string id PK "tc_<hex>"
        string name "Human-readable label"
        string description "Optional test description"
        json input_variables "Variable values for prompt template"
        json expected_outcomes "Assertions or expected target data"
        json tags "Categorization array"
        string category "Domain / functional classification"
        json metadata "Arbitrary structured metadata"
        datetime created_at "System timestamp UTC"
        datetime updated_at "System timestamp UTC"
    }

    TestSuite {
        string id PK "ts_<hex>"
        string name "Human-readable suite label"
        string description "Suite objectives and scope"
        json tags "Array of string tags"
        string prompt_family_id FK "Optional prompt family"
        string prompt_version_id FK "Optional specific prompt version"
        datetime created_at "System timestamp UTC"
        datetime updated_at "System timestamp UTC"
    }

    TestSuiteCase {
        string id PK "tsc_<hex>"
        string suite_id FK "test_suites.id (CASCADE)"
        string case_id FK "test_cases.id (CASCADE)"
        int order_index "Explicit deterministic sequence"
        datetime added_at "System timestamp UTC"
    }

    SuiteSnapshot {
        string id PK "snp_<hex>"
        string suite_id FK "test_suites.id (RESTRICT)"
        int snapshot_version "Monotonic version per suite"
        string snapshot_fingerprint "DATASET_V1:<sha256>"
        json snapshot_content "Frozen copy of all cases and inputs"
        int case_count "Number of member cases"
        json provenance_metadata "Source suite, commit, creator"
        datetime created_at "System timestamp UTC"
    }
```

---

## 3. Entity Specifications

### 3.1 `TestCase` (`test_cases`)
Represents an individual, atomic prompt evaluation input and its expected evaluation targets.

| Column | Type | Nullable | Default | Description |
|:---|:---|:---|:---|:---|
| `id` | `VARCHAR(36)` | No | `tc_<hex>` | Stable prefixed unique identifier. |
| `name` | `VARCHAR(255)` | No | — | Human-readable case label. |
| `description` | `TEXT` | Yes | `NULL` | Optional scenario description. |
| `input_variables` | `JSON` / `JSONB` | No | `'{}'` | Dictionary of variable key-values for prompt rendering. |
| `expected_outcomes`| `JSON` / `JSONB` | No | `'{}'` | Structured evaluation criteria and assertion targets. |
| `tags` | `JSON` / `JSONB` | No | `'[]'` | List of string tags for test case slicing. |
| `category` | `VARCHAR(100)` | Yes | `NULL` | Functional or domain categorization (e.g. `safety`, `math`). |
| `metadata` | `JSON` / `JSONB` | No | `'{}'` | Structured authoring metadata (mapped to Python `test_metadata`). |
| `created_at` | `TIMESTAMP` | No | `CURRENT_TIMESTAMP` | System creation timestamp (UTC). |
| `updated_at` | `TIMESTAMP` | No | `CURRENT_TIMESTAMP` | System update timestamp (UTC). |

*Indexes:*
- `idx_test_cases_name` on `name`
- `idx_test_cases_category` on `category`

### 3.2 `TestSuite` (`test_suites`)
Represents a curated collection of test cases organized for evaluation.

| Column | Type | Nullable | Default | Description |
|:---|:---|:---|:---|:---|
| `id` | `VARCHAR(36)` | No | `ts_<hex>` | Stable prefixed unique identifier. |
| `name` | `VARCHAR(255)` | No | — | Human-readable suite title. |
| `description` | `TEXT` | Yes | `NULL` | Purpose and scope of the test suite. |
| `tags` | `JSON` / `JSONB` | No | `'[]'` | Categorization tags. |
| `prompt_family_id`| `VARCHAR(36)` | Yes | `NULL` | Optional reference to target `PromptFamily`. |
| `prompt_version_id`| `VARCHAR(36)` | Yes | `NULL` | Optional reference to target `PromptVersion`. |
| `created_at` | `TIMESTAMP` | No | `CURRENT_TIMESTAMP` | System creation timestamp (UTC). |
| `updated_at` | `TIMESTAMP` | No | `CURRENT_TIMESTAMP` | System update timestamp (UTC). |

*Indexes:*
- `idx_test_suites_name` on `name`
- `idx_test_suites_prompt_family` on `prompt_family_id`
- `idx_test_suites_prompt_version` on `prompt_version_id`

### 3.3 `TestSuiteCase` (`test_suite_cases`)
Represents the ordered membership join between a `TestSuite` and a `TestCase`.

| Column | Type | Nullable | Default | Description |
|:---|:---|:---|:---|:---|
| `id` | `VARCHAR(36)` | No | `tsc_<hex>` | Membership record primary key. |
| `suite_id` | `VARCHAR(36)` | No | — | Foreign key to `test_suites.id` (`ON DELETE CASCADE`). |
| `case_id` | `VARCHAR(36)` | No | — | Foreign key to `test_cases.id` (`ON DELETE CASCADE`). |
| `order_index` | `INTEGER` | No | `0` | Explicit sequence order within the suite. |
| `added_at` | `TIMESTAMP` | No | `CURRENT_TIMESTAMP` | Timestamp when case was added. |

*Constraints & Indexes:*
- `uq_suite_case`: Unique constraint on `(suite_id, case_id)`. Prevents duplicate membership.
- `idx_suite_case_order`: Index on `(suite_id, order_index)` for ordered retrieval.

### 3.4 `SuiteSnapshot` (`suite_snapshots`)
Represents a permanently frozen, content-addressed snapshot of a test suite and all member cases.

| Column | Type | Nullable | Default | Description |
|:---|:---|:---|:---|:---|
| `id` | `VARCHAR(36)` | No | `snp_<hex>` | Snapshot identifier. |
| `suite_id` | `VARCHAR(36)` | No | — | Foreign key to `test_suites.id` (`ON DELETE RESTRICT`). |
| `snapshot_version`| `INTEGER` | No | — | Monotonically increasing version (1, 2, ...). |
| `snapshot_fingerprint`| `VARCHAR(80)`| No | — | `DATASET_V1:<sha256>` cryptographic fingerprint. |
| `snapshot_content`| `JSON` / `JSONB` | No | — | Complete serialized payload of all cases and inputs. |
| `case_count` | `INTEGER` | No | — | Total number of test cases at time of snapshot. |
| `provenance_metadata`| `JSON` / `JSONB` | No | `'{}'` | Provenance information (creator, commit, algorithm). |
| `created_at` | `TIMESTAMP` | No | `CURRENT_TIMESTAMP` | Immutable timestamp of snapshot creation. |

*Constraints & Indexes:*
- `uq_suite_snapshot_version`: Unique constraint on `(suite_id, snapshot_version)`.
- `idx_snapshot_fingerprint`: Index on `snapshot_fingerprint` for lookup and deduplication.

