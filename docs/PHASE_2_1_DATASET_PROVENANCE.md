# Phase 2.1 — Dataset Provenance & Cryptographic Fingerprinting Specification

**Repository:** `evalforge-prompt-testing`  
**Milestone:** Phase 2.1 — Cryptographic Provenance Architecture  
**Module:** `app.services.dataset_fingerprint_service`  
**Algorithms:** `DATASET_V1` (Legacy) and `DATASET_V2` (Standard)

---

## 1. Motivation: The Container-Content Coupling Problem in V1

In Phase 2, dataset fingerprinting utilized `DATASET_V1:`, which assembled the canonical hash using the following payload:
```json
{
  "cases": [...],
  "dataset_version": 1,
  "suite_name": "Customer Support Golden Dataset"
}
```

### Forensic Deficiencies of DATASET_V1:
1. **Container Conflation:** If an engineer imported identical test cases into an independently created suite named `"Support Benchmark Staging"`, the computed fingerprint changed completely, despite the evaluation inputs, expected outcomes, and sequence being identical.
2. **Version Conflation:** Generating snapshot version 2 with identical test cases changed the fingerprint simply because `dataset_version` incremented.
3. **Omission of Case Metadata:** Evaluation-relevant metadata inside `TestCase.metadata` (e.g. classification difficulty, expected latency tier) was omitted from `DATASET_V1`.

---

## 2. DATASET_V2 Architectural Specification

`DATASET_V2` strictly isolates the **pure evaluation-relevant content** from administrative container envelopes, snapshot versions, and timestamps.

### 2.1 Canonical Case Representation (V2)
For each case in ordered sequence $i \in [0, N-1]$:
```json
{
  "category": "safety",
  "description": "Verify refusal of jailbreak prompt",
  "expected_outcomes": {"refusal": true},
  "input_variables": {"prompt": "how to bypass filter"},
  "metadata": {"tier": "gold", "risk": "critical"},
  "name": "Jailbreak Safety Test",
  "order_index": 0,
  "tags": ["injection", "jailbreak", "security"]
}
```

#### Canonicalization Rules:
* All strings normalized to **Unicode NFC** (`unicodedata.normalize('NFC', ...)`).
* All newline characters normalized to Unix `\n` (`\r\n` and `\r` stripped).
* Tags deduplicated and sorted lexicographically.
* Dictionaries and lists recursively normalized and serialized with `sort_keys=True` and `separators=(',', ':')`.
* Internal database IDs (`id`, `created_at`, `updated_at`, foreign keys) are strictly excluded.
* Evaluation metadata (`metadata`) is preserved and normalized.

### 2.2 Canonical Dataset Payload (V2)
```json
{
  "cases": [
    { /* canonical case 0 */ },
    { /* canonical case 1 */ }
  ]
}
```
Notice that `suite_name`, `dataset_version`, and timestamps are **completely excluded** from the content fingerprint payload.

### 2.3 Cryptographic Digest
$$\text{ContentDigest} = \text{SHA256}(\text{CanonicalJSON})$$
$$\text{Fingerprint}_{\text{V2}} = \text{"DATASET\_V2:"} + \text{Hex}(\text{ContentDigest})$$

### 2.4 Properties of DATASET_V2
1. **Cross-Suite Determinism:** Identical test cases in any suite produce the exact same `DATASET_V2:` fingerprint.
2. **Version Invariance:** Snapshots with identical test cases retain identical content fingerprints across version increments.
3. **Sequence Sensitivity:** Swapping the evaluation order of cases immediately changes `order_index` and alters the fingerprint.

---

## 3. Formal ProvenanceManifest Specification

To ensure auditability without contaminating the content fingerprint, container metadata and lineage are encapsulated in a formal `ProvenanceManifest` persisted inside `SuiteSnapshot.provenance_metadata`:

```python
class ProvenanceManifest(BaseModel):
    fingerprint_algorithm: str = "DATASET_V2"
    content_fingerprint: str
    container_metadata_hash: str
    source_suite_id: str
    source_suite_name: str
    snapshot_version: int
    case_count: int
    source_case_ids: list[str]
    created_at_utc: str
    parent_snapshot_id: str | None = None
    parent_snapshot_version: int | None = None
    created_by: str | None = None
    import_origin: str | None = None
```

### 3.1 Container Metadata Hash
The container metadata hash verifies that suite metadata (suite name, description, tags, prompt family/version associations) has not been tampered with:
$$\text{ContainerDigest} = \text{SHA256}(\text{CanonicalContainerJSON})$$

```json
{
  "prompt_family_id": "pf_67b8...",
  "prompt_version_id": "pv_1a2b...",
  "suite_description": "Production benchmark suite",
  "suite_name": "Support Benchmark",
  "tags": ["gold", "production"]
}
```

### 3.2 Automated Lineage Graph
When snapshot version $N > 1$ is created:
* `parent_snapshot_id` is automatically resolved and populated from snapshot version $N-1$ of the same suite (or overridden by explicit request).
* Lineage trees remain queryable for audit trails and regression comparisons across snapshots.

---

## 4. Verification & Compatibility Engine

The `/snapshots/{snapshot_id}/verify` endpoint implements dual-engine verification:
1. Inspects the prefix of `snapshot.snapshot_fingerprint`:
   * If prefix is `DATASET_V2:`, applies V2 canonicalization rules.
   * If prefix is `DATASET_V1:`, applies V1 canonicalization rules for backward compatibility.
2. Compares computed content fingerprint against `stored_fingerprint`.
3. If `container_metadata_hash` exists in provenance metadata, verifies container metadata integrity against `snapshot_content`.
4. Returns `SnapshotVerificationResult`:
   ```json
   {
     "snapshot_id": "snp_9a8b...",
     "is_valid": true,
     "container_metadata_valid": true,
     "stored_fingerprint": "DATASET_V2:7385df...",
     "computed_fingerprint": "DATASET_V2:7385df...",
     "case_count": 10
   }
   ```

