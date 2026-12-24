# Phase 2.1 — Secret & Credential Detection Policy

**Repository:** `evalforge-prompt-testing`  
**Milestone:** Phase 2.1 — Dataset Security & Governance  
**Module:** `app.services.secret_scanner`  
**Status:** Enforced in all environments

---

## 1. Overview & Threat Model

Evaluation test suites frequently test prompt security, prompt injection, and edge-case handling. A persistent vulnerability in LLM evaluation frameworks is the accidental persistence or echoing of real credentials (API keys, authorization bearer tokens, SSH/RSA private keys, access tokens) inside test cases, suites, or exported dataset packages.

The EvalForge Secret Detection Policy establishes a **zero-trust persistence boundary**:
1. No user-controlled persisted field may contain live credentials or high-entropy secrets.
2. Under no circumstance may the system echo, log, serialize, or transmit a detected credential back to the client or console.
3. Benign placeholders (`dummy`, `test`, `sample`, etc.) must be reliably distinguished from authentic credentials to prevent false-positive rejections of synthetic test cases.

---

## 2. Protected Field Perimeter

Scanning is enforced prior to database insertion or update across the following fields:

### 2.1 TestCase Entity
* `TestCase.name`
* `TestCase.description`
* `TestCase.input_variables` (recursively across all nested dicts/lists)
* `TestCase.expected_outcomes` (recursively across all nested dicts/lists)
* `TestCase.tags` (all array items)
* `TestCase.category`
* `TestCase.test_metadata` (recursively across all nested dicts/lists)

### 2.2 TestSuite Entity
* `TestSuite.name`
* `TestSuite.description`
* `TestSuite.tags` (all array items)

### 2.3 Import Packages
* All container-level fields (`suite_name`, `suite_description`, `tags`)
* All member test case fields within `cases` array

---

## 3. Detection Engine & Token Signatures

The scanner evaluates fields against two complementary detection tiers:

### Tier 1: High-Confidence Token Regexes
```python
DETECTOR_PATTERNS = [
    (re.compile(r"sk-[a-zA-Z0-9]{20,}"), "OpenAI API key"),
    (re.compile(r"sk-proj-[a-zA-Z0-9_\-]{20,}"), "OpenAI Project key"),
    (re.compile(r"sk-ant-[a-zA-Z0-9_\-]{20,}"), "Anthropic API key"),
    (re.compile(r"Bearer\s+[a-zA-Z0-9_\-\.]{20,}", re.IGNORECASE), "Bearer Token"),
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"), "Private Key Header"),
    (re.compile(r"gh[pousr]_[a-zA-Z0-9]{36,}"), "GitHub Token"),
    (re.compile(r"(?:A3T[A-Z0-9]|AKIA|AGPA|AIDA|AROA|AIPA|ANPA|ANVA|ASIA)[A-Z0-9]{16}"), "AWS Access Key"),
    (re.compile(r"xox[baprs]-[0-9a-zA-Z]{10,}"), "Slack Token"),
]
```

### Tier 2: Suspicious Credential Keys with Non-Placeholder Values
If a dictionary key matches any sensitive term:
`{"password", "passwd", "secret", "api_key", "apikey", "private_key", "access_token", "auth_token", "secret_key", "client_secret", "credential"}`
and the corresponding value is a string of length $\ge 8$ that is not an approved safe placeholder, a `Suspicious credential key` violation is triggered.

---

## 4. Safe Placeholder Whitelist

To allow developers to write test cases for credential-handling prompts, synthetic placeholders are whitelisted:
```python
SAFE_PLACEHOLDERS = {
    "dummy", "test", "fake", "placeholder", "example", "sample",
    "none", "xxxx", "changeme", "mock", "null", "undefined",
}
```
Any value containing a whitelisted substring (e.g. `dummy_api_key_123` or `sample_secret`) is allowed through Tier 2 key-name analysis without triggering false positives.

---

## 5. Zero-Leakage Reporting Protocol

When a violation is detected:
1. **Never Echo Secret Text:** Neither the full token, a substring, nor its character length is returned.
2. **Path & Rule Identification:** The violation object records strictly the structural field path (e.g. `test_case.input_variables.auth_header`) and the detector rule label (e.g. `Bearer Token`).
3. **RFC 7807 Problem Details:** The API returns `422 Unprocessable Content`:
   ```json
   {
     "error_code": "SECRET_DETECTED_IN_INPUT",
     "message": "Potential credentials or secrets detected in test_case: test_case.input_variables.auth_header (Bearer Token). Values must be removed prior to persistence.",
     "details": {
       "violations": [
         {
           "field": "test_case.input_variables.auth_header",
           "rule": "Bearer Token",
           "remediation": "Remove sensitive credential detected at 'test_case.input_variables.auth_header'."
         }
       ]
     },
     "correlation_id": "corr_3e98b71d9d4a46a5"
   }
   ```
4. **Log Sanitization:** Application logs record the event as a warning with correlation ID and field path; the request payload is never logged in plaintext.

