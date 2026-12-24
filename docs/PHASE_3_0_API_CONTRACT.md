# EvalForge Project 04 — Phase 3.0
## Execution REST API Contract Specification

**Repository:** `evalforge-prompt-testing`  
**Port:** `8003`  
**Role:** Senior API Architect and Backend Systems Engineer  
**Status:** Architectural Specification & Design (Phase 3.0 — Design Only)  
**Date:** 2026-11-10  

---

## 1. Executive Summary

This document specifies the versioned REST API contract for executing test suite snapshots against immutable prompt versions in **EvalForge Project 04**.

### Architectural Principles:
1. **Explicit DTO Boundaries:** Internal database models (`ExecutionRun`, `ExecutionCaseResult`, `ProviderAttempt`, `AssertionResult`) are strictly insulated behind Pydantic v2 request/response schemas.
2. **RFC 7807 Problem Details:** All client and server errors return standardized `application/problem+json` bodies.
3. **Idempotency & Deduplication:** Execution creation supports an optional `idempotency_key` header/field preventing duplicate runs and duplicate billing from retried client requests.
4. **Zero Credential Exposure:** API contracts never accept, store, or return raw LLM provider API keys.

---

## 2. API Endpoint Inventory

All routes are versioned under the canonical `/api/v1` path prefix:

| Method | Path | Purpose | Query / Path Parameters | Success Code |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/executions` | Create and enqueue an execution run | N/A | `201 Created` / `200 OK` (dedup) |
| `GET` | `/api/v1/executions` | List executions with optional filters | `prompt_version_id`, `snapshot_id`, `status`, `limit`, `offset` | `200 OK` |
| `GET` | `/api/v1/executions/{id}` | Retrieve execution run status & metadata | `id: str` | `200 OK` |
| `GET` | `/api/v1/executions/{id}/summary` | Retrieve analytical summary, percentiles, token cost | `id: str` | `200 OK` |
| `GET` | `/api/v1/executions/{id}/cases` | List paginated case results with assertion outcomes | `id: str`, `status: str`, `limit: int`, `offset: int` | `200 OK` |
| `GET` | `/api/v1/executions/{id}/cases/{case_id}/attempts` | List individual provider attempts and retry traces | `id: str`, `case_id: str` | `200 OK` |
| `POST` | `/api/v1/executions/{id}/cancel` | Cooperatively cancel an in-flight or queued run | `id: str` | `200 OK` |

---

## 3. Request & Response Schemas (Pydantic v2)

### 3.1 `POST /api/v1/executions`
Creates a new execution run. If `idempotency_key` matches an existing execution, returns the existing record (`200 OK`).

#### Request Schema: `ExecutionCreateRequest`
```json
{
  "prompt_version_id": "ver_01j7b9z1q8m4k8x2",
  "snapshot_id": "snp_01j7b9z3r9n5l9y3",
  "provider": "mock",
  "model_identifier": "gpt-4o-mini-2024-07-18",
  "execution_config": {
    "temperature": 0.0,
    "top_p": 1.0,
    "max_tokens": 1024,
    "seed": 42,
    "stop_sequences": [],
    "max_concurrency": 5,
    "timeout_seconds": 30.0,
    "max_retries": 3,
    "allow_ambiguous_retries": false
  },
  "assertion_config": {
    "default_assertions": [
      {
        "evaluator_type": "json_validity",
        "assertion_name": "Check Valid JSON"
      }
    ],
    "case_overrides": {
      "case_01j7b9...": [
        {
          "evaluator_type": "exact_match",
          "assertion_name": "Exact Output Check",
          "config": {"expected": "Target String", "case_sensitive": true}
        }
      ]
    }
  },
  "idempotency_key": "ci-job-build-8492"
}
```

#### Response Schema: `ExecutionResponse` (`HTTP 201 Created`)
```json
{
  "id": "run_01j7b9z5t0p6m0z4",
  "prompt_family_id": "pf_01j7b9z0p7l3j7w1",
  "prompt_version_id": "ver_01j7b9z1q8m4k8x2",
  "prompt_fingerprint": "PROMPT_V2:4b825dc642cb6eb9a060e54bf8d69288fbee4904ce6243d6c008746c9cd725e7",
  "prompt_fingerprint_version": "PROMPT_V2",
  "suite_id": "ts_01j7b9z2q8m4k8x2",
  "snapshot_id": "snp_01j7b9z3r9n5l9y3",
  "dataset_fingerprint": "DATASET_V2:8f434346648f6b96df89dda901c5176b10f60766574347819f52b93216453adc",
  "dataset_fingerprint_version": "DATASET_V2",
  "execution_fingerprint": "EXEC_V1:9a8b7c6d5e4f3a2b1c0d9e8f7a6b5c4d3e2f1a0b9c8d7e6f5a4b3c2d1e0f9a8b",
  "provider": "mock",
  "model_identifier": "gpt-4o-mini-2024-07-18",
  "status": "QUEUED",
  "case_count": 25,
  "passed_case_count": 0,
  "failed_case_count": 0,
  "errored_case_count": 0,
  "skipped_case_count": 0,
  "total_input_tokens": 0,
  "total_output_tokens": 0,
  "total_latency_ms": 0,
  "estimated_cost_usd": 0.0,
  "idempotency_key": "ci-job-build-8492",
  "created_at_utc": "2026-11-10T02:40:00Z",
  "started_at_utc": null,
  "completed_at_utc": null
}
```

---

### 3.2 `GET /api/v1/executions/{id}/summary`
Returns an aggregated analytical summary of the execution run.

#### Response Schema: `ExecutionSummaryResponse` (`HTTP 200 OK`)
```json
{
  "execution_id": "run_01j7b9z5t0p6m0z4",
  "status": "COMPLETED_WITH_FAILURES",
  "duration_seconds": 18.42,
  "case_metrics": {
    "total_cases": 25,
    "passed": 23,
    "failed": 2,
    "errored": 0,
    "skipped": 0,
    "pass_rate_pct": 92.0
  },
  "token_metrics": {
    "total_input_tokens": 5420,
    "total_output_tokens": 1840,
    "total_tokens": 7260,
    "estimated_cost_usd": 0.003185
  },
  "latency_metrics": {
    "min_ms": 280,
    "p50_ms": 420,
    "p90_ms": 890,
    "p99_ms": 1450,
    "max_ms": 1520,
    "mean_ms": 485.6
  },
  "assertion_metrics": {
    "total_assertions_evaluated": 50,
    "passed": 48,
    "failed": 2,
    "errored": 0,
    "failure_breakdown_by_evaluator": {
      "exact_match": 1,
      "json_schema": 1
    }
  },
  "provider_attempt_metrics": {
    "total_attempts": 27,
    "initial_attempts": 25,
    "retried_attempts": 2,
    "rate_limits_encountered": 2,
    "ambiguous_timeouts_encountered": 0
  }
}
```

---

### 3.3 `GET /api/v1/executions/{id}/cases`
Lists individual case results with pagination and filtering.

#### Query Parameters:
- `status`: Optional filter (`PASSED`, `FAILED`, `ERROR`, `CANCELLED`).
- `limit`: Default `50`, maximum `200`.
- `offset`: Default `0`.

#### Response Schema: `ExecutionCaseListResponse` (`HTTP 200 OK`)
```json
{
  "total": 25,
  "limit": 50,
  "offset": 0,
  "items": [
    {
      "id": "ecr_01j7b9z6u1q7n1a5",
      "case_id": "tc_01j7b9z1q8m4k8x1",
      "order_index": 0,
      "case_name": "Basic Greeting Smoke Test",
      "status": "PASSED",
      "latency_ms": 340,
      "input_tokens": 120,
      "output_tokens": 45,
      "attempt_count": 1,
      "actual_output": "Hello! How can I assist you today?",
      "actual_output_hash": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
      "assertions": [
        {
          "evaluator_type": "contains",
          "assertion_name": "Must contain greeting",
          "status": "PASSED",
          "score": 1.0,
          "message": null
        }
      ]
    }
  ]
}
```

---

### 3.4 `GET /api/v1/executions/{id}/cases/{case_id}/attempts`
Retrieves granular attempt diagnostics for troubleshooting network or retry anomalies.

#### Response Schema: `ProviderAttemptListResponse` (`HTTP 200 OK`)
```json
{
  "execution_id": "run_01j7b9z5t0p6m0z4",
  "case_id": "tc_01j7b9z1q8m4k8x1",
  "attempts": [
    {
      "attempt_number": 1,
      "provider": "openai",
      "model_identifier": "gpt-4o-mini",
      "status": "RATE_LIMIT",
      "http_status_code": 429,
      "provider_request_id": "req_01j7b9z7...",
      "latency_ms": 180,
      "error_code": "rate_limit_exceeded",
      "error_message": "Requests per minute quota exceeded. Retry after 2 seconds.",
      "is_retryable": true,
      "started_at_utc": "2026-11-10T02:40:02Z",
      "completed_at_utc": "2026-11-10T02:40:02Z"
    },
    {
      "attempt_number": 2,
      "provider": "openai",
      "model_identifier": "gpt-4o-mini",
      "status": "SUCCESS",
      "http_status_code": 200,
      "provider_request_id": "req_01j7b9z8...",
      "latency_ms": 340,
      "input_tokens": 120,
      "output_tokens": 45,
      "error_code": null,
      "error_message": null,
      "is_retryable": false,
      "started_at_utc": "2026-11-10T02:40:04Z",
      "completed_at_utc": "2026-11-10T02:40:05Z"
    }
  ]
}
```

---

### 3.5 `POST /api/v1/executions/{id}/cancel`
Requests cooperative cancellation of a queued or running execution run.

#### Response Schema: `ExecutionCancelResponse` (`HTTP 200 OK`)
```json
{
  "id": "run_01j7b9z5t0p6m0z4",
  "status": "CANCELLED",
  "message": "Execution cancellation initiated. In-flight requests will terminate gracefully.",
  "cases_completed_before_cancellation": 14,
  "cases_cancelled": 11
}
```

---

## 4. RFC 7807 Error Handling Specifications

All errors return structured JSON conforming to `RFC 7807 Problem Details`:

### Example: Unexecutable Prompt Version (`HTTP 422 Unprocessable Content`)
```json
{
  "type": "https://evalforge.ai/errors/prompt-not-executable",
  "title": "Prompt Version Not Executable",
  "status": 422,
  "detail": "Cannot execute against prompt version 'ver_01j7b...': status is 'DRAFT'. Only 'PUBLISHED' prompt versions can be executed.",
  "instance": "/api/v1/executions",
  "code": "PROMPT_NOT_PUBLISHED",
  "details": {
    "prompt_version_id": "ver_01j7b...",
    "current_status": "DRAFT",
    "required_status": "PUBLISHED"
  }
}
```

### Example: Snapshot Missing Variables Contract (`HTTP 422 Unprocessable Content`)
```json
{
  "type": "https://evalforge.ai/errors/variable-contract-mismatch",
  "title": "Variable Contract Mismatch",
  "status": 422,
  "detail": "Snapshot test cases do not satisfy required prompt variables.",
  "instance": "/api/v1/executions",
  "code": "VARIABLE_CONTRACT_MISMATCH",
  "details": {
    "missing_variables": ["user_input", "context"],
    "failing_case_count": 3
  }
}
```

