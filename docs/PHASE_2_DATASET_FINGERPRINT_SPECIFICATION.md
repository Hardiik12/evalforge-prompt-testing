# EvalForge Project 04 — Phase 2: Dataset Fingerprint Specification (DATASET_V1)

**Standard Identifier:** `DATASET_FINGERPRINT_V1`  
**Prefix:** `DATASET_V1:`  
**Hash Algorithm:** SHA-256 (FIPS 180-4)  
**Encoding:** UTF-8 Canonical JSON  
**Implementation:** `app/services/dataset_fingerprint_service.py`  

---

## 1. Motivation

In prompt testing and regression detection, reproducing an evaluation benchmark requires cryptographic certainty that the test cases, their input parameters, and their expected assertions have not drifted over time.

Relying on database primary keys (e.g. hashing a list of UUIDs) is insufficient because a record's contents could be modified in-place while keeping its primary key unchanged. The `DATASET_V1:` specification computes a deterministic, content-addressed fingerprint across the entire evaluation-relevant dataset.

---

## 2. Canonicalization Specification

The canonical payload is structured with three top-level keys: `"cases"`, `"dataset_version"`, and `"suite_name"`.

```json
{
  "cases": [
    {
      "category": "<nfc-string-or-null>",
      "description": "<nfc-string-or-null>",
      "expected_outcomes": { ... },
      "input_variables": { ... },
      "name": "<nfc-string>",
      "order_index": <int>,
      "tags": ["<nfc-string>", ...]
    }
  ],
  "dataset_version": <int>,
  "suite_name": "<nfc-string>"
}
```

### 2.1 Case Ordering & Sequence Preservation
The `"cases"` array preserves the explicit `order_index` sequence established in `TestSuiteCase`. Unlike variable definitions (which are sorted alphabetically), test case execution sequence in a suite is intentional and semantically meaningful. Swapping the order of two test cases changes the canonical payload and alters the resulting fingerprint.

### 2.2 Unicode NFC Normalization
All text fields—including `suite_name`, case `name`, `description`, `category`, string tags, string values in `input_variables`, and string values in `expected_outcomes`—are recursively normalized to **Unicode NFC** (`unicodedata.normalize("NFC", text)`).
- Composed `café` (`\u00e9`) and decomposed `café` (`e\u0301`) produce identical canonical representations and digests.

### 2.3 Excluded Administrative Metadata
To ensure the same logical dataset produces identical fingerprints when imported across different databases or environments, non-deterministic database identifiers are excluded:
- Excluded: `id`, `case_id`, `suite_id`, `created_at`, `updated_at`, `added_at`.
- Included: Case `name`, `description`, `category`, `tags` (lexicographically sorted), `input_variables`, `expected_outcomes`, and `order_index`.

### 2.4 JSON Serialization Parameters
The canonical JSON string is produced via standard Python `json.dumps`:
- `sort_keys=True` (ensures all JSON dictionary keys are lexicographically ordered).
- `separators=(",", ":")` (eliminates all extraneous whitespace).
- `ensure_ascii=False` (preserves raw UTF-8 characters without ASCII escapes).

---

## 3. Fingerprint Calculation Formula

$$\text{CanonicalJSON} = \text{json\_dumps}(\text{CanonicalDatasetPayload}, \text{sort\_keys}=\text{True}, \text{separators}=(\text{","}, \text{":"}), \text{ensure\_ascii}=\text{False})$$

$$\text{SHA256Hex} = \text{SHA256}(\text{CanonicalJSON}.\text{encode}(\text{"utf-8"})).\text{hexdigest}()$$

$$\text{DatasetFingerprint} = \text{"DATASET\_V1:"} + \text{SHA256Hex}$$

---

## 4. Test Vectors

The implementation is verified across 8 automated test vectors (`tests/test_dataset_fingerprint.py`):

### Vector 1: Minimal Single-Case Dataset
- Suite Name: `"Suite Alpha"`
- Version: `1`
- Cases:
  ```json
  [
    {
      "name": "Case 1",
      "input_variables": {"query": "hello"},
      "expected_outcomes": {"contains": "world"},
      "tags": ["smoke"]
    }
  ]
  ```
- Canonical JSON:
  `{"cases":[{"category":null,"description":null,"expected_outcomes":{"contains":"world"},"input_variables":{"query":"hello"},"name":"Case 1","order_index":0,"tags":["smoke"]}],"dataset_version":1,"suite_name":"Suite Alpha"}`
- Fingerprint: Starts with `DATASET_V1:` and remains deterministic across runs.

### Vector 2: Input Variable Sensitivity
- Changing `input_variables["v"]` from `1` to `2` modifies the SHA-256 digest.

### Vector 3: Expected Outcome Sensitivity
- Changing `expected_outcomes["target"]` from `"A"` to `"B"` modifies the SHA-256 digest.

### Vector 4: Sequence Sensitivity
- Sequence `[CaseA, CaseB]` produces a distinct fingerprint from sequence `[CaseB, CaseA]`.

### Vector 5: Unicode Normalization
- Decomposed Unicode (`café`) normalizes to NFC (`café`), yielding an identical fingerprint.

### Vector 6: Tag Ordering Invariance
- Tags `["beta", "alpha"]` and `["alpha", "beta"]` sort identically to `["alpha", "beta"]`, producing an identical fingerprint.

### Vector 7: Administrative ID Independence
- Modifying `case_id` or `suite_id` has zero impact on the resulting fingerprint.

