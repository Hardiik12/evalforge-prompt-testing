# EvalForge Project 04 — Prompt Fingerprint Specification (V1)

**Standard Identifier:** `PROMPT_FINGERPRINT_V1`  
**Prefix:** `PROMPT_V1:`  
**Hash Algorithm:** SHA-256 (FIPS 180-4)  
**Encoding:** UTF-8 canonical JSON  

---

## 1. Motivation

In an evaluation framework, reproducing test runs requires cryptographic proof that the exact prompt messages and variable schemas have not drifted. Even subtle changes (e.g. whitespace changes, altered roles, or redefined variable types) can change LLM output distributions.

The `PROMPT_V1:` fingerprint provides a deterministic, collision-resistant identifier computed solely from the semantic prompt contents.

---

## 2. Canonicalization Rules

The canonical payload is constructed as a dictionary with two top-level keys: `"messages"` and `"variable_definitions"`.

### 2.1 Messages Normalization
`messages` is an ordered list of message objects. Sequence is preserved.

Each message object contains:
- `role`: Lowercase, stripped string (`system`, `developer`, `user`, or `assistant`).
- `template`: Normalized string where all carriage returns (`\r\n` and `\r`) are converted to Unix newlines (`\n`).

### 2.2 Variable Definitions Normalization
`variable_definitions` is a list of variable definition objects, **sorted lexicographically by `name`** to guarantee ordering invariance.

Each variable object contains:
- `name`: Lowercase identifier string.
- `type`: Lowercase string (`string`, `number`, `boolean`, or `json`).
- `is_required`: Boolean (`true` or `false`).
- `default`: Literal JSON value or `null`.
- `description`: String or `null`.

### 2.3 JSON Serialization Format
The canonical JSON representation is generated using standard canonical parameters:
- `sort_keys=True`
- `separators=(",", ":")` (no whitespace between elements or key-value pairs)
- `ensure_ascii=False`

---

## 3. Fingerprint Calculation Formula

$$\text{CanonicalJSON} = \text{json\_dumps}(\text{CanonicalPayload}, \text{sort\_keys}=\text{True}, \text{separators}=(\text{","}, \text{":"}))$$

$$\text{SHA256Hex} = \text{SHA256}(\text{CanonicalJSON}.\text{encode}(\text{"utf-8"})).\text{hexdigest}()$$

$$\text{PromptFingerprint} = \text{"PROMPT\_V1:"} + \text{SHA256Hex}$$

---

## 4. Test Vectors

### Vector 1: Minimal Prompt
- Messages: `[{"role": "user", "template": "Hello world"}]`
- Variables: `[]`
- Canonical JSON: `{"messages":[{"role":"user","template":"Hello world"}],"variable_definitions":[]}`
- Fingerprint: `PROMPT_V1:09b7eb931d8cceafb5a03e1b0a827bc5ce4443178225e01103c80a56e5dfd4f8`

### Vector 2: Multi-Role with Variables
- Messages:
  - `role`: `"system"`, `template`: `"You are helpful."`
  - `role`: `"user"`, `template`: `"Hello {{ name }}"`
- Variables:
  - `name`: `name`, `type`: `string`, `is_required`: `true`
- Canonical JSON:
  `{"messages":[{"role":"system","template":"You are helpful."},{"role":"user","template":"Hello {{ name }}"}],"variable_definitions":[{"default":null,"description":null,"is_required":true,"name":"name","type":"string"}]}`

---

## 5. Specification of PROMPT_V2

In addition to `PROMPT_V1:`, the framework implements `PROMPT_V2:` (prefix `PROMPT_V2:`) for enhanced Unicode and metadata handling:

1. **Unicode NFC Normalization:**
   All strings (message templates, variable names, and string default values) are recursively normalized to Unicode NFC (`unicodedata.normalize("NFC", text)`). This guarantees that composed (`\u00e9`) and decomposed (`e\u0301`) glyphs yield identical digests.
2. **Exclusion of Variable Descriptions:**
   Variable descriptions (`description`) are authoring documentation and are excluded from the canonical contract payload in V2. Editing a description string will not invalidate downstream benchmark cache keys or execution signatures.
3. **Opt-in Selection:**
   Callers select `PROMPT_V2:` via `compute_prompt_fingerprint(messages, variables, version="V2")`. Default remains `"V1"` for backward compatibility.


