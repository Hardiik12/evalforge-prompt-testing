# Phase 2.1 — Dataset Import & Export Security Architecture

**Repository:** `evalforge-prompt-testing`  
**Milestone:** Phase 2.1 — Application Security & Ingestion Hardening  
**Module:** `app.services.dataset_service`, `app.schemas.dataset`  
**Status:** Certified

---

## 1. Threat Model & Ingestion Boundaries

Dataset packages allow evaluation teams to export, share, and ingest benchmark test cases across development, staging, and air-gapped CI environments. Importing untrusted external JSON packages introduces critical security risks:

| Threat Vector | Attack Scenario | Defense Implemented in Phase 2.1 |
| :--- | :--- | :--- |
| **Denial of Service (Deep Recursion)** | Highly nested JSON structures causing call-stack exhaustion (Billion Laughs / JSON bomb) | Recursive nesting limit enforced at depth $\le 20$ |
| **Denial of Service (Memory Exhaustion)** | Multi-gigabyte JSON payloads exhausting worker process RAM | Strict payload size boundary ($10\text{MB}$) |
| **Tampered Benchmarks** | In-transit tampering of expected outcomes or test prompts | Cryptographic fingerprint check against `expected_fingerprint` |
| **Credential Ingestion** | Inadvertent import of real tokens, keys, or passwords embedded in case inputs or descriptions | Universal recursive secret scanning across all container and case fields |
| **Partial / Inconsistent Ingestion** | Batch failure midway through import leaving partial orphaned test cases | Atomic transactional rollback (`strict=True`) |
| **ID Leakage / Collisions** | Exporting internal database UUIDs leading to collision or schema enumeration | Portable serialization excluding internal database identifiers |

---

## 2. Structural & Resource Constraints

### 2.1 Payload Size Boundary
* Maximum allowed import payload size is set to **$10\text{MB}$** (`MAX_IMPORT_PAYLOAD_SIZE = 10 * 1024 * 1024`).
* Payloads exceeding this threshold are rejected by middleware / reverse-proxy boundaries before full deserialization.

### 2.2 Recursion & Nesting Depth Limit
Before processing any entity, `check_nesting_depth` traverses the dictionary:
```python
MAX_NESTING_DEPTH = 20

def check_nesting_depth(data: Any, current_depth: int = 1, max_depth: int = MAX_NESTING_DEPTH) -> None:
    if current_depth > max_depth:
        raise DatasetImportError(
            f"Dataset payload exceeds maximum allowed nesting depth of {max_depth} levels.",
            details={"max_depth": max_depth, "depth_reached": current_depth},
        )
```
Any payload exceeding 20 levels of nesting immediately raises `DatasetImportError` (HTTP 422).

---

## 3. Cryptographic Tamper Detection

When importing an evaluation dataset envelope that includes an `expected_fingerprint`:
1. The import service determines the fingerprint algorithm (V1 or V2) based on the string prefix (`DATASET_V1:` or `DATASET_V2:`).
2. The service calculates the deterministic canonical fingerprint of the supplied cases.
3. If the calculated digest does not match `expected_fingerprint` byte-for-byte, the operation is aborted:
   ```json
   {
     "error_code": "DATASET_IMPORT_ERROR",
     "message": "Dataset payload tampering detected: expected fingerprint 'DATASET_V2:000...', but computed 'DATASET_V2:738...'.",
     "details": {
       "expected_fingerprint": "DATASET_V2:000...",
       "computed_fingerprint": "DATASET_V2:738..."
     }
   }
   ```
This prevents malicious or corrupted benchmark tampering between export and execution.

---

## 4. Transactional Atomicity: Strict vs Permissive Mode

The `DatasetImportRequest` envelope supports a `strict: bool` parameter (default `False` for backward compatibility, `True` for CI/CD gates):

### 4.1 Strict Mode (`strict=True`)
* **Upfront Validation:** Verifies that no duplicate test case names exist within the payload.
* **Pre-persistence Secret Audit:** Validates that zero credentials exist across all cases.
* **All-or-Nothing Execution:** If any case validation fails (e.g. Case 5 of 10 contains an invalid schema or credentials), the database session immediately issues `session.rollback()`.
* **Zero Orphan Guarantee:** Zero test suites, test cases, or memberships remain in the database upon failure.

### 4.2 Permissive Mode (`strict=False`)
* Valid cases are persisted and added to the suite.
* Malformed or secret-infected cases are skipped and recorded in the `errors` array.
* The API returns HTTP 201 with `cases_imported`, `cases_skipped`, and the detailed `errors` list.

---

## 5. Export Security & Privacy Isolation

When exporting a test suite via `GET /api/v1/test-suites/{suite_id}/export`:
* Internal administrative primary keys (`TestCase.id`, `TestSuite.id`, `TestSuiteCase.id`) are **never emitted**.
* System timestamps (`created_at`, `updated_at`, `added_at`) are excluded.
* Only portable domain attributes (`name`, `description`, `input_variables`, `expected_outcomes`, `tags`, `category`, `metadata`) are exported.
* Export envelope contains `format_version` (`EVALFORGE_DATASET_V1` or `EVALFORGE_DATASET_V2`) and the verifiable `export_fingerprint`.

