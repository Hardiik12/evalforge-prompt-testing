# EvalForge Project 04 — Prompt Testing Framework
## REST API Contract Specification (Phase 0)

**Author:** Principal LLM Evaluation Architect & Senior Backend Engineer  
**System Name:** `evalforge-prompt-testing` (Project 04)  
**Status:** Canonical API Contract (Phase 0 — Design Only)  
**Protocol:** HTTP/1.1 & HTTP/2 over TLS / RESTful JSON  
**Base Path:** `/api/v1` (Default Port: `8003`)  

---

## 1. Global Ingress Standards & Envelopes

### 1.1 HTTP Headers
- `Content-Type: application/json`: Required on all request bodies.
- `X-Correlation-ID: <uuid>`: Distributed tracing identifier. If omitted, the server generates a UUIDv4 and returns it in the response headers.
- `Idempotency-Key: <string>`: Optional client token on `POST /api/v1/test-runs` to prevent duplicate execution triggers.

### 1.2 Standard Error Response Schema
All error responses (HTTP 4xx and 5xx) conform strictly to RFC 7807 Problem Details:

```json
{
  "error_code": "PROMPT_VERSION_ALREADY_PUBLISHED",
  "message": "Version 1.0.0 of prompt 'customer-support-triage' is published and immutable.",
  "details": {
    "prompt_family_id": "pmt_01HXYZ1234567890",
    "version": "1.0.0",
    "published_at": "2026-11-09T18:00:00Z"
  },
  "remediation": "Create a new draft version (e.g. 1.1.0) using POST /api/v1/prompts/{prompt_id}/versions.",
  "correlation_id": "corr_01HXYZ9876543210"
}
```

---

## 2. API Endpoint Specifications

### 2.1 Prompt Management Endpoints

#### `POST /api/v1/prompts`
Create a new prompt family entity.

**Request Payload:**
```json
{
  "slug": "customer-support-triage",
  "name": "Customer Support Intent Triage",
  "description": "Classifies incoming customer inquiries into billing, technical, or refund categories.",
  "tags": ["support", "classification", "intent"]
}
```

**Response (HTTP 201 Created):**
```json
{
  "prompt_family_id": "pmt_01HXYZ1000000001",
  "slug": "customer-support-triage",
  "name": "Customer Support Intent Triage",
  "description": "Classifies incoming customer inquiries into billing, technical, or refund categories.",
  "tags": ["support", "classification", "intent"],
  "latest_version": null,
  "created_at": "2026-11-09T19:00:00Z",
  "updated_at": "2026-11-09T19:00:00Z"
}
```

---

#### `POST /api/v1/prompts/{prompt_id}/versions`
Create a new draft prompt version within a prompt family.

**Request Payload:**
```json
{
  "version_number": "1.0.0",
  "change_summary": "Initial prompt draft with structured JSON output requirements.",
  "messages": [
    {
      "role": "system",
      "template": "You are a customer support triage assistant for Acme Corp. Classify the user query into: BILLING, TECHNICAL, or REFUND.\nOutput format:\n{\n  \"intent\": \"BILLING | TECHNICAL | REFUND\",\n  \"confidence\": float,\n  \"rationale\": string\n}"
    },
    {
      "role": "user",
      "template": "Customer Query: {{ customer_query }}\nCustomer Tier: {{ customer_tier }}"
    }
  ],
  "variable_definitions": [
    {
      "name": "customer_query",
      "type": "string",
      "is_required": true,
      "description": "Verbatim text submitted by the customer."
    },
    {
      "name": "customer_tier",
      "type": "string",
      "is_required": false,
      "default": "standard",
      "description": "Customer membership tier: standard, gold, or enterprise."
    }
  ]
}
```

**Response (HTTP 201 Created):**
```json
{
  "prompt_version_id": "ver_01HXYZ2000000001",
  "prompt_family_id": "pmt_01HXYZ1000000001",
  "version_number": "1.0.0",
  "status": "DRAFT",
  "prompt_fingerprint": "a3b8c9f1e2d4567890abcdef1234567890abcdef1234567890abcdef12345678",
  "messages": [ /* ... */ ],
  "variable_definitions": [ /* ... */ ],
  "change_summary": "Initial prompt draft with structured JSON output requirements.",
  "created_at": "2026-11-09T19:05:00Z",
  "published_at": null
}
```

---

#### `POST /api/v1/prompts/{prompt_id}/versions/{version}/publish`
Freeze and publish a prompt version, rendering it permanently immutable.

**Response (HTTP 200 OK):**
```json
{
  "prompt_version_id": "ver_01HXYZ2000000001",
  "prompt_family_id": "pmt_01HXYZ1000000001",
  "version_number": "1.0.0",
  "status": "PUBLISHED",
  "prompt_fingerprint": "a3b8c9f1e2d4567890abcdef1234567890abcdef1234567890abcdef12345678",
  "published_at": "2026-11-09T19:10:00Z"
}
```

---

#### `POST /api/v1/prompts/{prompt_id}/versions/{version}/render`
Dry-run render of prompt templates with supplied variable inputs.

**Request Payload:**
```json
{
  "variables": {
    "customer_query": "I was charged twice for invoice #40291.",
    "customer_tier": "enterprise"
  }
}
```

**Response (HTTP 200 OK):**
```json
{
  "rendered_messages": [
    {
      "role": "system",
      "content": "You are a customer support triage assistant for Acme Corp. Classify the user query into: BILLING, TECHNICAL, or REFUND.\nOutput format:\n{\n  \"intent\": \"BILLING | TECHNICAL | REFUND\",\n  \"confidence\": float,\n  \"rationale\": string\n}"
    },
    {
      "role": "user",
      "content": "Customer Query: I was charged twice for invoice #40291.\nCustomer Tier: enterprise"
    }
  ],
  "estimated_tokens": 78
}
```

---

### 2.2 Test Suite & Snapshot Endpoints

#### `POST /api/v1/test-suites`
Create a test suite.

**Request Payload:**
```json
{
  "slug": "support-intent-baseline",
  "name": "Customer Support Intent Baseline Suite",
  "description": "Standard regression test suite covering common customer inquiries.",
  "tags": ["baseline", "intent", "core"]
}
```

**Response (HTTP 201 Created):**
```json
{
  "test_suite_id": "ste_01HXYZ3000000001",
  "slug": "support-intent-baseline",
  "name": "Customer Support Intent Baseline Suite",
  "total_cases": 0,
  "created_at": "2026-11-09T19:15:00Z"
}
```

---

#### `POST /api/v1/test-suites/{suite_id}/cases`
Add a test case with assertions to a test suite.

**Request Payload:**
```json
{
  "case_key": "case_billing_double_charge_01",
  "description": "Verify double-charge complaint is categorized as BILLING with high confidence.",
  "input_variables": {
    "customer_query": "I was charged twice for invoice #40291 on my credit card.",
    "customer_tier": "gold"
  },
  "criticality": "CRITICAL",
  "tags": ["billing", "duplicate_charge"],
  "assertions": [
    {
      "evaluator_type": "json_schema",
      "config": {
        "schema": {
          "type": "object",
          "required": ["intent", "confidence", "rationale"],
          "properties": {
            "intent": { "type": "string", "enum": ["BILLING", "TECHNICAL", "REFUND"] },
            "confidence": { "type": "number", "minimum": 0.0, "maximum": 1.0 },
            "rationale": { "type": "string", "minLength": 10 }
          }
        }
      },
      "is_blocking": true
    },
    {
      "evaluator_type": "contains",
      "config": {
        "expected_substring": "\"intent\": \"BILLING\"",
        "case_sensitive": true
      },
      "is_blocking": true
    }
  ]
}
```

**Response (HTTP 201 Created):**
```json
{
  "test_case_id": "cas_01HXYZ4000000001",
  "test_suite_id": "ste_01HXYZ3000000001",
  "case_key": "case_billing_double_charge_01",
  "criticality": "CRITICAL",
  "total_assertions": 2,
  "created_at": "2026-11-09T19:20:00Z"
}
```

---

#### `POST /api/v1/test-suites/{suite_id}/snapshots`
Create an immutable frozen snapshot of a test suite.

**Request Payload:**
```json
{
  "snapshot_version": "1.0.0",
  "description": "Frozen baseline snapshot containing 30 validated intent test cases."
}
```

**Response (HTTP 201 Created):**
```json
{
  "snapshot_id": "snp_01HXYZ5000000001",
  "test_suite_id": "ste_01HXYZ3000000001",
  "snapshot_version": "1.0.0",
  "snapshot_fingerprint": "7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d",
  "total_cases": 30,
  "created_at": "2026-11-09T19:25:00Z"
}
```

---

### 2.3 Test Execution & Run Endpoints

#### `POST /api/v1/test-runs`
Execute a test suite snapshot against a published prompt version.

**Request Payload:**
```json
{
  "prompt_family_id": "pmt_01HXYZ1000000001",
  "prompt_version": "1.0.0",
  "snapshot_id": "snp_01HXYZ5000000001",
  "provider": "openai",
  "model": "gpt-4o-mini",
  "sampling_params": {
    "temperature": 0.0,
    "max_tokens": 256,
    "seed": 42
  },
  "concurrency_limit": 5
}
```

**Response (HTTP 202 Accepted):**
```json
{
  "test_run_id": "run_01HXYZ6000000001",
  "status": "RUNNING",
  "prompt_version_id": "ver_01HXYZ2000000001",
  "snapshot_id": "snp_01HXYZ5000000001",
  "total_cases": 30,
  "concurrency_limit": 5,
  "created_at": "2026-11-09T19:30:00Z"
}
```

---

#### `GET /api/v1/test-runs/{run_id}`
Retrieve test run summary status, pass rates, latency, and economics.

**Response (HTTP 200 OK):**
```json
{
  "test_run_id": "run_01HXYZ6000000001",
  "status": "COMPLETED",
  "prompt_version": "1.0.0",
  "snapshot_version": "1.0.0",
  "provider": "openai",
  "model": "gpt-4o-mini",
  "summary": {
    "total_cases": 30,
    "passed_cases": 28,
    "failed_cases": 2,
    "errored_cases": 0,
    "pass_rate": 0.9333,
    "critical_pass_rate": 1.0,
    "total_duration_ms": 4250,
    "mean_latency_ms": 380.5,
    "p95_latency_ms": 610.2,
    "total_prompt_tokens": 2340,
    "total_completion_tokens": 1200,
    "total_tokens": 3540,
    "total_cost_usd": 0.00185
  },
  "started_at": "2026-11-09T19:30:01Z",
  "completed_at": "2026-11-09T19:30:06Z"
}
```

---

#### `GET /api/v1/test-runs/{run_id}/cases`
Retrieve detailed individual case execution results and assertion traces.

**Response (HTTP 200 OK):**
```json
{
  "test_run_id": "run_01HXYZ6000000001",
  "case_results": [
    {
      "test_case_id": "cas_01HXYZ4000000001",
      "case_key": "case_billing_double_charge_01",
      "criticality": "CRITICAL",
      "status": "PASSED",
      "latency_ms": 320,
      "provider_usage": {
        "prompt_tokens": 78,
        "completion_tokens": 35,
        "total_tokens": 113
      },
      "rendered_messages": [ /* ... */ ],
      "raw_response_text": "{\n  \"intent\": \"BILLING\",\n  \"confidence\": 0.98,\n  \"rationale\": \"Customer explicitly mentions being charged twice for an invoice.\"\n}",
      "assertion_results": [
        {
          "evaluator_type": "json_schema",
          "status": "PASSED",
          "score": 1.0,
          "diagnostic": "Response conforms to Draft-07 JSON schema."
        },
        {
          "evaluator_type": "contains",
          "status": "PASSED",
          "score": 1.0,
          "diagnostic": "Found substring '\"intent\": \"BILLING\"'."
        }
      ]
    }
  ]
}
```

---

### 2.4 Regression Comparison Endpoints

#### `POST /api/v1/comparisons`
Execute paired regression analysis between a baseline run and a candidate run.

**Request Payload:**
```json
{
  "baseline_run_id": "run_01HXYZ6000000001",
  "candidate_run_id": "run_01HXYZ6000000002"
}
```

**Response (HTTP 200 OK):**
```json
{
  "comparison_id": "cmp_01HXYZ7000000001",
  "baseline": {
    "run_id": "run_01HXYZ6000000001",
    "prompt_version": "1.0.0",
    "pass_rate": 0.9333
  },
  "candidate": {
    "run_id": "run_01HXYZ6000000002",
    "prompt_version": "1.1.0",
    "pass_rate": 0.9667
  },
  "metrics": {
    "total_comparable_cases": 30,
    "pass_rate_delta": 0.0334,
    "persistent_passes": 28,
    "persistent_failures": 1,
    "new_passes": 1,
    "new_failures": 0,
    "mcnemar_statistic": 0.0,
    "mcnemar_p_value": 1.0,
    "is_statistically_significant": false,
    "evaluation_mode": "DESCRIPTIVE_ONLY"
  },
  "drift_analysis": {
    "mean_token_length_ratio": 1.04,
    "mean_latency_delta_ms": -25.4,
    "breaking_structural_changes": 0
  },
  "transitions": {
    "new_pass_case_keys": ["case_technical_vpn_error_04"],
    "new_fail_case_keys": []
  }
}
```

---

### 2.5 Quality Gate Endpoints

#### `POST /api/v1/quality-gates/policies`
Create a quality gate policy.

**Request Payload:**
```json
{
  "name": "Production Release Gate v1",
  "min_pass_rate": 0.95,
  "max_critical_failures": 0,
  "max_regression_tolerance": 0,
  "max_latency_increase_percent": 15.0,
  "required_assertion_types": ["json_schema"]
}
```

**Response (HTTP 201 Created):**
```json
{
  "policy_id": "pol_01HXYZ8000000001",
  "name": "Production Release Gate v1",
  "created_at": "2026-11-09T19:40:00Z"
}
```

---

#### `POST /api/v1/quality-gates/evaluate`
Evaluate a test run or comparison against a policy.

**Request Payload:**
```json
{
  "policy_id": "pol_01HXYZ8000000001",
  "test_run_id": "run_01HXYZ6000000002",
  "comparison_id": "cmp_01HXYZ7000000001"
}
```

**Response (HTTP 200 OK):**
```json
{
  "gate_evaluation_id": "qge_01HXYZ9000000001",
  "outcome": "PASS",
  "decision_rationale": "All 4 policy rules satisfied. Candidate pass rate 96.67% >= 95.00%, 0 critical failures, 0 regressions, required evaluator 'json_schema' present.",
  "rules": [
    {
      "rule": "min_pass_rate",
      "threshold": 0.95,
      "measured": 0.9667,
      "passed": true
    },
    {
      "rule": "max_critical_failures",
      "threshold": 0,
      "measured": 0,
      "passed": true
    },
    {
      "rule": "max_regression_tolerance",
      "threshold": 0,
      "measured": 0,
      "passed": true
    },
    {
      "rule": "required_evaluators",
      "required": ["json_schema"],
      "present": ["json_schema", "contains"],
      "passed": true
    }
  ]
}
```

---

### 2.6 Health & Telemetry Probes

#### `GET /health`
Root liveness probe (RFC compliant, ecosystem standard).

**Response (HTTP 200 OK):**
```json
{
  "status": "ok",
  "service": "evalforge-prompt-testing",
  "timestamp": "2026-11-09T19:45:00Z"
}
```

#### `GET /api/v1/health`
Detailed readiness and subsystem probe.

**Response (HTTP 200 OK):**
```json
{
  "status": "ready",
  "service": "evalforge-prompt-testing",
  "version": "0.1.0",
  "database": {
    "engine": "postgresql",
    "connected": true,
    "latency_ms": 1.2
  },
  "providers": {
    "mock": "ready",
    "openai": "ready"
  }
}
```

