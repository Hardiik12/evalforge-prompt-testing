# EvalForge Project 04 — Phase 1.2: Fingerprint Semantic Specification

**Repository:** `evalforge-prompt-testing`  
**Milestone:** Phase 1.2 — Final Integrity Closure & PostgreSQL Validation  
**Date:** November 2026  
**Auditor:** Independent Cryptographic Provenance Engineer & Backend Systems Architect  

---

## 1. Executive Summary

This document specifies the canonical fingerprinting algorithms used by the EvalForge Prompt Testing Framework to establish cryptographic provenance for prompt templates and their variable schemas. 

It provides an in-depth forensic analysis of the initial `PROMPT_V1:` algorithm, identifies key edge cases regarding Unicode normalization, default value handling, and description sensitivity, and establishes the formal specification and implementation of `PROMPT_V2:`.

---

## 2. Forensic Analysis of `PROMPT_V1:`

### 2.1 Specification & Implementation
The `PROMPT_V1:` algorithm creates a canonical JSON payload representing the prompt version, encodes it as UTF-8, computes the SHA-256 digest, and prefixes the result with `PROMPT_V1:`.

```
Payload Structure:
{
  "messages": [
    {"role": "<lowercase-trimmed-role>", "template": "<normalized-line-endings>"},
    ...
  ],
  "variable_definitions": [
    {
      "default": <json-compatible-value-or-null>,
      "description": "<string-or-null>",
      "is_required": <bool>,
      "name": "<variable-name>",
      "type": "<lowercase-trimmed-type>"
    },
    ... (sorted alphabetically by variable name)
  ]
}
```

### 2.2 Semantic Edge Cases in `PROMPT_V1:`

#### 1. Unicode Normalization Sensitivity (NFC vs NFD)
- **Observation:** `PROMPT_V1:` operates on raw UTF-8 encoded bytes. It does not perform Unicode canonical decomposition or composition.
- **Evidence:** Composed Unicode (`café` with precomposed `\u00e9`) and decomposed Unicode (`café` with `e` followed by combining acute accent `\u0301`) represent the exact same visual glyph and semantic meaning. However, their byte sequences are different (5 bytes vs 6 bytes in UTF-8).
- **Result:** In `PROMPT_V1:`, composed and decomposed strings yield different SHA-256 hashes:
  - `café` (NFC) → `PROMPT_V1:22db596...`
  - `café` (NFD) → `PROMPT_V1:8f4c102...`
- **Impact:** Copy-pasting text from certain macOS clipboards, PDF extractors, or web forms can silently change the prompt fingerprint without changing the human-visible prompt content.

#### 2. Explicit Null vs Missing Default Values
- **Observation:** In Python/Pydantic schemas, an omitted default value evaluates to `None`. Similarly, passing `default=None` explicitly sets `None`.
- **Evidence:** Both omitted defaults and explicit `None` serialize to JSON `null` (`"default": null`).
- **Result:** In `PROMPT_V1:`, omitted defaults and explicit `null` defaults yield identical fingerprints (verified in Test Vector 7).

#### 3. Variable Description Sensitivity
- **Observation:** In `PROMPT_V1:`, `canonical_vars` includes `"description": desc or None`.
- **Evidence:** If an author clarifies a variable description (e.g., updating `"user id"` to `"authoritative system user identifier"`), the canonical JSON string changes.
- **Impact Analysis:** 
  - Variable descriptions are authoring documentation.
  - The runtime template rendering engine (`template_engine.py`) and the downstream LLM only receive the rendered messages (`messages_template` with variable substitution).
  - The variable description is never passed to the LLM during prompt execution.
  - In `PROMPT_V1:`, fixing a typo in documentation invalidates downstream benchmark caches and execution hashes, treating documentation changes as prompt contract breaks.

---

## 3. Specification of `PROMPT_V2:`

To resolve these semantic limitations, `PROMPT_V2:` introduces two key refinements while preserving full determinism:
1. **Mandatory Unicode NFC Normalization.**
2. **Exclusion of Non-Executable Documentation Metadata (Descriptions).**

### 3.1 `PROMPT_V2:` Payload Architecture

```
PROMPT_V2 Payload:
{
  "messages": [
    {
      "role": "<lowercase-trimmed-role>",
      "template": "<nfc-normalized-line-ending-normalized-template>"
    },
    ... (preserved sequence)
  ],
  "variable_definitions": [
    {
      "default": <recursively-nfc-normalized-default-or-null>,
      "is_required": <bool>,
      "name": "<nfc-normalized-trimmed-name>",
      "type": "<lowercase-trimmed-type>"
    },
    ... (sorted alphabetically by variable name)
  ]
}
```

### 3.2 Key Refinements in `PROMPT_V2:`

1. **Unicode NFC Canonicalization:**
   All text fields (`template`, variable `name`, string default values, and nested strings within JSON default structures) are normalized via Python's standard `unicodedata.normalize("NFC", text)`:
   ```python
   def normalize_unicode_nfc(value: Any) -> Any:
       if isinstance(value, str):
           return unicodedata.normalize("NFC", value)
       elif isinstance(value, dict):
           return {normalize_unicode_nfc(k): normalize_unicode_nfc(v) for k, v in value.items()}
       elif isinstance(value, list):
           return [normalize_unicode_nfc(item) for item in value]
       return value
   ```
   Under `PROMPT_V2:`, `café` (NFC) and `café` (NFD) produce identical digests.

2. **Decoupling Documentation from Execution Contract:**
   `variable_definitions[].description` is omitted from the `PROMPT_V2:` payload.
   - Variable `name`, `type`, `is_required`, and `default` remain strictly enforced because they govern runtime validation and template substitution.
   - Updating variable descriptions for human documentation purposes does not invalidate downstream benchmark cache keys or execution hashes.

3. **Prefix & Serialization:**
   - Serialized via `json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`.
   - Hashed using SHA-256.
   - Formatted as `PROMPT_V2:{sha256_hex}`.

---

## 4. Test Vector Catalog (16 Comprehensive Vectors)

The framework validates canonicalization and fingerprinting across 16 explicit test vectors (`tests/test_prompt_fingerprint_vectors.py`):

| Vector | Focus | Input Variation | Expected Behavior |
|:---|:---|:---|:---|
| **01** | Dict key sorting | Reordered nested keys in JSON default values | Identical fingerprint |
| **02** | Variable definition order | List of variables in different initial sequences | Identical fingerprint |
| **03** | Message sequence | Reordered conversation messages (System/User) | Distinct fingerprint |
| **04** | Line ending normalization | CRLF (`\r\n`) vs LF (`\n`) in message template | Identical fingerprint |
| **05** | V1 Unicode handling | Composed (NFC) vs Decomposed (NFD) in V1 | Distinct fingerprint (V1 byte-exact) |
| **06** | Numeric types | Integer `1` vs Float `1.0` in default values | Distinct fingerprint |
| **07** | Null default handling | Explicit `default: None` vs omitted default | Identical fingerprint |
| **08** | Nested JSON payloads | Different inner contents in JSON defaults | Distinct fingerprint |
| **09** | Empty vs whitespace | Template `""` vs template `" "` | Distinct fingerprint |
| **10** | Inner whitespace | Single space vs double space in template | Distinct fingerprint |
| **11** | Role normalization | Mixed-case roles (`"USER"`, `"user"`, `" User "`) | Identical fingerprint |
| **12** | Metadata independence | Changes to non-prompt metadata (family tags, etc.) | Identical fingerprint |
| **13** | V2 Unicode NFC | Composed (NFC) vs Decomposed (NFD) in V2 | Identical fingerprint (`PROMPT_V2:...`) |
| **14** | V2 Description insensitivity | Updating variable documentation descriptions | Identical fingerprint in V2 |
| **15** | V2 Nested Unicode | Decomposed Unicode in nested JSON defaults | Identical fingerprint in V2 |
| **16** | Version validation | Requesting unsupported version (e.g., `V99`) | Raises `ValueError` |

---

## 5. Backward Compatibility & Migration Policy

1. **Default Version:**
   `compute_prompt_fingerprint` retains `version="V1"` as its default argument to ensure 100% backward compatibility with all existing Phase 1 models, database records, and API routes.
2. **Opt-in V2 Support:**
   Callers can request V2 fingerprinting by passing `version="V2"` or `version="PROMPT_V2"`.
3. **Future Migration:**
   When migrating stored prompt versions to `PROMPT_V2:`, existing records remain identifiable by their prefix (`PROMPT_V1:` vs `PROMPT_V2:`), avoiding any ambiguity in evaluation registries.

