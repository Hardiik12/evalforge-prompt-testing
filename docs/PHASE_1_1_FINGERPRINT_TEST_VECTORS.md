# EvalForge Project 04 — Phase 1.1 Fingerprint Test Vectors

**Specification:** `PROMPT_FINGERPRINT_V1` (`PROMPT_V1:`)  
**Canonical Algorithm:** Deterministic UTF-8 JSON + SHA-256 (FIPS 180-4)  
**Verification Suite:** `tests/test_prompt_fingerprint_vectors.py` (12 / 12 Passing)  

---

## 1. Specification Audit Matrix

| Vector # | Transformation Description | Expected Behavior | Rationale |
|---|---|---|---|
| **01** | Reordered JSON object keys in variable definitions or defaults | **PRESERVES** | Keys are sorted recursively by `json.dumps(..., sort_keys=True)`. |
| **02** | Reordered variable definitions in list | **PRESERVES** | `variable_definitions` are sorted lexicographically by `name`. |
| **03** | Reordered prompt messages | **CHANGES** | Sequence of messages represents conversation turn order. |
| **04** | CRLF (`\r\n`) vs LF (`\n`) line endings | **PRESERVES** | `normalize_line_endings()` normalizes all line breaks to Unix `\n`. |
| **05** | Unicode normalization (NFC vs NFD) | **CHANGES** | PROMPT_V1 evaluates raw UTF-8 byte streams. Composed and decomposed code points differ at byte level. |
| **06** | Integer (`1`) vs Float (`1.0`) values | **CHANGES** | JSON distinguishes integer from floating-point token representation. |
| **07** | Omitted default vs explicit `null` | **PRESERVES** | Both normalize to JSON `null`. |
| **08** | Nested JSON content changes | **CHANGES** | Modifying inner payload values changes canonical hash. |
| **09** | Empty string (`""`) vs whitespace (`" "`) | **CHANGES** | Whitespace tokens are semantic in prompt engineering. |
| **10** | Template internal whitespace changes | **CHANGES** | Altering spacing alters LLM tokenizer boundaries. |
| **11** | Message role normalization (`USER` vs `user`) | **PRESERVES** | Roles are normalized via `.lower().strip()`. |
| **12** | Non-contract metadata changes (tags, summary) | **PRESERVES** | Only `messages` and `variable_definitions` form the evaluation contract. |

---

## 2. Explicit Test Vectors

### Vector 01: Reordered JSON Keys
- **Input A:** `{"alpha": 1, "beta": 2, "gamma": {"inner_b": "y", "inner_a": "x"}}`
- **Input B:** `{"beta": 2, "gamma": {"inner_a": "x", "inner_b": "y"}, "alpha": 1}`
- **Canonical JSON:**
  ```json
  {"messages":[{"role":"user","template":"Config: {{ cfg }}"}],"variable_definitions":[{"default":{"alpha":1,"beta":2,"gamma":{"inner_a":"x","inner_b":"y"}},"description":null,"is_required":true,"name":"cfg","type":"json"}]}
  ```
- **Digest:** `PROMPT_V1:ec1dc4e9fa8f5c94fa1f38fa094d4d6215c0e15967bbfd84fcf1cbbdffb9adcb`

### Vector 04: CRLF Normalization
- **Input A:** `"System Prompt\r\nLine Two\r\nLine Three\r\n"`
- **Input B:** `"System Prompt\nLine Two\nLine Three\n"`
- **Digest:** Both resolve to `PROMPT_V1:479b15bc478ec09be52467d58faebc488347f29f05f156d15b0266f8be35749f`

### Vector 06: Integer vs Float
- **Input (1):** `default=1` -> Digest `PROMPT_V1:06a2818c7ca5439a77918a598971f11c7fa823d0c410aa6919dbd763a45c36fc`
- **Input (1.0):** `default=1.0` -> Digest `PROMPT_V1:100344d95ba34246fa48f8045610ec871c53e7f41e57c664b4c4714dbf55562d`
- **Verification:** Distinct digests confirmed.

### Vector 11: Role Normalization
- **Roles Tested:** `"USER"`, `"user"`, `" User "`
- **Digest:** Identical `PROMPT_V1:2976b92ffefcb7535ba6d027bcfe0c406322ad1ea2314bcce4f82875f5606628`

