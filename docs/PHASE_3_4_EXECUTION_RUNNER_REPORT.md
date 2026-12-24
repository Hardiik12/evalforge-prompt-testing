# EvalForge Project 04 — Phase 3.4: Execution Runner & Case Orchestration Report

**Author:** Principal LLM Evaluation Architect, Distributed Systems Engineer & Evaluation Platform Engineer  
**Date:** 2026-11-10  
**Repository:** `evalforge-prompt-testing` (Port 8003)  
**Milestone:** Phase 3.4 — Execution Runner & Case Orchestration  
**Baseline Test Count:** 344 passing tests (317 SQLite, 27 live PostgreSQL 18.3)  
**Final Test Count:** 359 passing tests (331 SQLite, 28 live PostgreSQL 18.3) — +15 net new tests, 0 failures, 0 regressions, 0 linter violations  

---

## 1. IMPLEMENTED

Phase 3.4 implements the complete end-to-end execution runner that integrates all foundational capabilities delivered across Phases 1 through 3.3:
- **Phase 1:** Immutable prompt families and versions, Jinja2 templating, and `PROMPT_V2` cryptographic fingerprinting.
- **Phase 2 / 2.1:** Test case registry, suite membership ordering, frozen `SuiteSnapshot` point-in-time captures, and `DATASET_V2` fingerprinting.
- **Phase 3.1:** Execution persistence models (`ExecutionRun`, `ExecutionCaseResult`, `ProviderAttempt`, `AssertionResult`, `ExecutionEvent`).
- **Phase 3.2:** Vendor-neutral provider abstraction, `MockProviderAdapter`, resilient HTTP client with full-jitter exponential backoff, Retry-After header parsing, ambiguous timeout handling, and financial micro-cost calculation.
- **Phase 3.3:** Deterministic `AssertionEngine`, 8 pluggable evaluators, and atomic database persistence with secret sanitization.

### 1.1 Core Components Added in Phase 3.4

1. **`ExecutionRunnerService` (`app/services/execution_runner_service.py`):**
   - Central orchestration service executing a frozen test suite snapshot against an immutable published prompt version.
   - Manages preflight identity verification, state machine lifecycle transitions, Jinja2 template rendering, provider invocation with retry tracking, assertion suite evaluation, per-case database persistence, real-time budget enforcement, cooperative cancellation, and post-run summary rollup.

2. **In-Process Concurrency Limiter (`asyncio.Semaphore`):**
   - Configurable bounded concurrency ($k \in [1, 50]$, default 5) regulating simultaneous provider network requests.
   - Protects local socket pools and provider rate limits from connection exhaustion.
   - Synchronizes database driver access on shared sessions via an asynchronous lock (`asyncio.Lock`), guaranteeing zero driver collisions or transaction deadlocks while allowing network I/O to run fully in parallel.

3. **Per-Case Transactional Isolation:**
   - Every completed test case commits its `ExecutionCaseResult`, associated `ProviderAttempt` rows, and evaluated `AssertionResult` rows immediately to the database upon case completion.
   - Eliminates data loss: if a long-running execution is cancelled mid-flight or interrupted, all previously completed cases are permanently preserved.

4. **Cooperative Cancellation Token (`asyncio.Event`):**
   - Cancellation tokens checked at every pipeline boundary: prior to scheduling, before prompt rendering, and before provider invocation.
   - When cancelled, in-flight operations terminate cleanly, unstarted cases transition to `CANCELLED`, and the parent run transitions to `CANCELLED`.

5. **Financial Budget Guardrails & Real-Time Spend Tracking:**
   - Evaluates accumulated financial cost against `ExecutionRun.max_budget_usd` after each test case completion.
   - Automatically trips the circuit breaker if the cap is reached, marking remaining cases as `CANCELLED` (`failure_code="BUDGET_EXCEEDED"`) and transitioning the parent run to `COMPLETED_WITH_FAILURES`.

6. **Comprehensive Analytical Summary (`get_execution_summary`):**
   - Generates an analytical payload including duration, pass rates, token metrics, latency percentiles ($P_{\min}, P_{50}, P_{90}, P_{99}, P_{\max}, P_{\text{mean}}$), assertion breakdowns by evaluator, and provider retry attempt metrics.

7. **Dependency Injection Factory (`app/api/deps.py`):**
   - Exported `get_execution_runner_service` for clean integration with FastAPI dependency injection.

---

## 2. EXECUTION LIFECYCLE

The runner strictly implements the eleven-stage execution lifecycle specified in Phase 3.0:

```mermaid
flowchart TD
    subgraph Intake["1. Request Intake & Verification"]
        RUN["ExecutionRun (Status: QUEUED)"]
        PV_CHK["Verify PromptVersion (PUBLISHED, PROMPT_V2)"]
        SNP_CHK["Verify SuiteSnapshot (Cases > 0, DATASET_V2)"]
    end

    subgraph StateRun["2. Lifecycle Transition"]
        TRANS["Transition to RUNNING<br/>started_at stamped"]
    end

    subgraph Orchestrator["3. Case Concurrency Orchestrator"]
        SEM{"asyncio.Semaphore<br/>max_concurrency: 1-50"}
        CANCEL{"Cancellation Token<br/>Check"}
        BUDGET{"Budget Cap<br/>Check"}
    end

    subgraph CasePipeline["4. Case Execution Pipeline"]
        REND["Prompt Template Rendering<br/>(render_messages)"]
        PROV["Provider Invocation & Retries<br/>(execute_request_with_retries)"]
        ATT["Record ProviderAttempt Rows"]
        ASST["Evaluate Assertion Suite<br/>(AssertionEngine)"]
        PERS["Persist Case & Assertion Results"]
    end

    subgraph Finalization["5. Rollup & Terminal State"]
        METRICS["Aggregate Tokens, Latencies, Costs"]
        TERM{"Terminal State Decision"}
        COMP["COMPLETED (100% Passed)"]
        COMP_FAIL["COMPLETED_WITH_FAILURES (≥1 Failed/Budget)"]
        CANCEL_ST["CANCELLED (User/Timeout)"]
    end

    RUN --> PV_CHK
    PV_CHK --> SNP_CHK
    SNP_CHK --> TRANS
    TRANS --> CANCEL
    CANCEL --> BUDGET
    BUDGET --> SEM
    SEM --> REND
    REND --> PROV
    PROV --> ATT
    ATT --> ASST
    ASST --> PERS
    PERS --> METRICS
    METRICS --> TERM
    TERM -->|0 Failures| COMP
    TERM -->|≥1 Failure| COMP_FAIL
    TERM -->|User Cancel| CANCEL_ST
```

### State Transition Invariants

| Current State | Target State | Preconditions | Trigger Condition |
| :--- | :--- | :--- | :--- |
| `QUEUED` | `RUNNING` | Run exists; Prompt & Snapshot verified | Worker initiates task dispatch |
| `QUEUED` | `CANCELLED` | Run not started | Cancellation token pre-set or cancel request received |
| `RUNNING` | `COMPLETED` | All cases finished successfully | 0 assertion failures, 0 provider errors, 0 render errors |
| `RUNNING` | `COMPLETED_WITH_FAILURES` | All cases processed | $\ge 1$ assertion failed, provider error, render error, or budget exceeded |
| `RUNNING` | `CANCELLED` | In-flight execution interrupted | User cancellation token triggered mid-flight |
| `RUNNING` | `FAILED` | Preflight tampering or systemic error | Fingerprint verification failure or unhandled runner exception |

---

## 3. FROZEN INPUT VALIDATION

The execution runner enforces strict immutability and provenance constraints before any test case is evaluated:
1. **Prompt Version Status:**
   - Must be strictly `PUBLISHED`.
   - Attempting to execute against a `DRAFT` or `DEPRECATED` prompt version raises `PromptNotExecutableError` (`HTTP 422`) and marks the run `FAILED`.
2. **Prompt Cryptographic Fingerprint:**
   - The stored `prompt_fingerprint` is verified against the recomputed `PROMPT_V2` (or `PROMPT_V1`) SHA-256 digest over the prompt version's message templates and variable definitions.
   - Any database tampering triggers `ExecutionVerificationError` and transitions the run to `FAILED`.
3. **Suite Snapshot Content & Fingerprint:**
   - The frozen snapshot must contain $\ge 1$ test cases (`case_count > 0`). Empty snapshots raise `SnapshotNotExecutableError`.
   - The stored `dataset_fingerprint` is verified against the recomputed `DATASET_V2` (or `DATASET_V1`) SHA-256 digest over the frozen ordered cases.
   - Any tampering immediately halts execution with `ExecutionVerificationError`.
4. **Frozen Case Input Isolation:**
   - The runner **never** re-queries the mutable `TestCase` table. All case inputs, variable bindings, and expected outcomes are read directly from `snapshot.snapshot_content["cases"]`.

---

## 4. PROMPT RENDERING

Prompt hydration is executed by `app/services/template_engine.py:render_messages`:
- **Safe Single-Pass Substitution:** Template placeholders (`{{ var_name }}`) are hydrated in a single pass without recursive evaluation, eliminating template injection vulnerabilities.
- **Strict Variable Type Checking:** Provided inputs are strictly validated against declared types (`string`, `number`, `boolean`, `json`).
- **Case-Level Isolation of Render Failures:**
  If an individual case in a snapshot contains malformed input variables (e.g., passing an integer to a string variable or omitting a required variable):
  - The rendering engine raises `VariableTypeError` or `MissingVariableError`.
  - The runner catches the error and isolates it to that specific case:
    - Sets `ExecutionCaseResult.status = "FAILED"`.
    - Sets `failure_code = "RENDER_ERROR"`.
    - Sets `failure_summary = str(error)`.
    - Skips provider invocation and assertion evaluation for that case.
  - All other valid test cases in the snapshot continue to execute normally.

---

## 5. MOCK PROVIDER INTEGRATION

Vendor-independent provider invocation is managed via `ProviderAdapterFactory`:
- **Pluggable Adapter Registry:** Adapters implement `LLMProviderAdapter.generate(ProviderRequest) -> ProviderResponse`.
- **Deterministic Simulation (`MockProviderAdapter`):**
  - Configurable `MockRule` matching by model and prompt text.
  - Deterministic token usage reporting (`input_tokens`, `output_tokens`, `total_tokens`).
  - Synthetic latency simulation.
  - Failure injection:
    - `AUTH` (HTTP 401) $\to$ `ProviderAuthenticationError` (`is_retryable=False`).
    - `SERVER_ERROR` (HTTP 503) $\to$ `ProviderUnavailableError` (`is_retryable=True`).
    - `RATE_LIMIT` (HTTP 429) $\to$ `ProviderRateLimitError` (`is_retryable=True`, parsed `retry_after`).
    - `TIMEOUT` $\to$ `ProviderTimeoutError`.
    - `AMBIGUOUS_TIMEOUT` (HTTP 504) $\to$ `ProviderAmbiguousTimeoutError` (`is_ambiguous=True`).
- **Resilient Retry Loop (`ResilientHttpClient`):**
  - Manages bounded retries ($k \le \text{max\_retries}$) with full-jitter exponential backoff.
  - Every attempt (initial and retries) captures `AttemptTelemetry` and is persisted into `provider_attempts`.
  - Non-retryable errors abort immediately on attempt 1 without wasteful backoff delays.

---

## 6. ASSERTION INTEGRATION

Assertions are evaluated via the deterministic `AssertionEngine` (Phase 3.3):
- **Hierarchical Assertion Resolution:**
  For each test case, assertions are gathered and merged from:
  1. Case-specific expectations defined in `snapshot_content["cases"][i]["expected_outcomes"]["assertions"]`.
  2. Case-specific overrides configured in `run.assertion_config["case_overrides"][case_id]`.
  3. Suite-wide default assertions configured in `run.assertion_config["default_assertions"]` or `run.assertion_config["assertions"]`.
- **Normalizing Specifications:**
  - Evaluator types normalized (`evaluator_type` or `assertion_type`).
  - Human-readable names assigned or defaulted (`name` or `assertion_name`).
  - Nested `config` dictionaries safely unpacked to match evaluator models.
- **Evaluation & Persistence (`AssertionService`):**
  - Evaluates all specifications in order, respecting dependency chaining (`depends_on`).
  - Persists each outcome in `assertion_results` table with continuous score $[0.0, 1.0]$, execution duration, and failure diagnostics.
  - Automatic credential redaction strips API keys from failure messages and diagnostic values.
- **Case Outcome Mapping:**
  - If all assertions pass (or 0 assertions configured) $\to$ Case `status = "SUCCESS"`.
  - If $\ge 1$ assertion fails or errors $\to$ Case `status = "FAILED"`, `failure_code = "ASSERTION_FAILED"`, and `failure_summary` lists failing assertions.

---

## 7. CASE-LEVEL PERSISTENCE

All persistence operations maintain strict transaction boundaries and audit integrity:
- **Immediate Case Commits:** Each test case result commits atomically upon completion. Partial progress is durably saved in SQLite / PostgreSQL, ensuring survival of progress across worker restarts or user cancellations.
- **Audit Trails:**
  - `ExecutionCaseResult`: stores `status`, `rendered_prompt` (JSON), `response_content`, `input_tokens`, `output_tokens`, `latency_ms`, `actual_cost_usd`, `failure_code`, `failure_summary`, `started_at`, and `completed_at`.
  - `ProviderAttempt`: records every network socket attempt, HTTP status, token counts, and sanitized error taxonomy.
  - `AssertionResult`: records every assertion specification, status (`PASSED`, `FAILED`, `ERROR`, `SKIPPED`), expected and actual values, and latency.
  - `ExecutionEvent`: records append-only state transition events (`RUN_QUEUED`, `STATE_RUNNING`, `STATE_COMPLETED`, `RUN_COMPLETED`).

---

## 8. EXECUTION SUMMARY

The runner computes an analytical summary via `get_execution_summary(run_id: str)`:

```json
{
  "execution_id": "run_9a2b3c4d5e6f...",
  "status": "COMPLETED",
  "duration_seconds": 2.45,
  "case_metrics": {
    "total_cases": 3,
    "passed": 3,
    "failed": 0,
    "errored": 0,
    "cancelled": 0,
    "pass_rate_pct": 100.0
  },
  "token_metrics": {
    "total_input_tokens": 44,
    "total_output_tokens": 17,
    "total_tokens": 61,
    "actual_cost_usd": 0.000000
  },
  "latency_metrics": {
    "min_ms": 15,
    "p50_ms": 15,
    "p90_ms": 25,
    "p99_ms": 25,
    "max_ms": 25,
    "mean_ms": 18.3
  },
  "assertion_metrics": {
    "total_assertions_evaluated": 3,
    "passed": 3,
    "failed": 0,
    "errored": 0,
    "failure_breakdown_by_evaluator": {}
  },
  "provider_attempt_metrics": {
    "total_attempts": 3,
    "initial_attempts": 3,
    "retried_attempts": 0,
    "rate_limits_encountered": 0,
    "ambiguous_timeouts_encountered": 0
  }
}
```

---

## 9. CONCURRENCY

In-process concurrency is regulated by `asyncio.Semaphore(max_concurrency)`:
- Clamped strictly between $1$ and $50$ (default $5$).
- Verified via `test_runner_bounded_concurrency_respected`:
  - 6 cases scheduled with `max_concurrency = 2`.
  - Adapter injected with artificial delay ($20\text{ ms}$).
  - Active in-flight calls continuously tracked; verified that peak concurrent provider invocations never exceeded 2.
- Shared SQLAlchemy `AsyncSession` driver calls are serialized via an internal async lock (`_session_lock`), eliminating database driver socket contention while allowing asynchronous provider requests to run concurrently.

---

## 10. CANCELLATION

Cooperative cancellation is implemented via `asyncio.Event`:
1. **Pre-Dispatch Cancellation (`test_runner_cooperative_cancellation_pre_dispatch`):**
   - If the cancellation token is set before task dispatch, the execution run immediately transitions to `CANCELLED` (`failure_code="USER_CANCELLED"`).
   - Zero cases are dispatched or billed.
2. **Mid-Flight Cancellation (`test_runner_mid_flight_cancellation_preserves_completed_cases`):**
   - In-flight completed cases commit to the database with `status = "SUCCESS"`.
   - Remaining unstarted cases are recorded with `status = "CANCELLED"`, `failure_code = "CANCELLED"`.
   - Parent run transitions to `status = "CANCELLED"`.

---

## 11. BUDGET ACCOUNTING

Financial budget guardrails prevent unexpected billing:
- Prices calculated per model in micro-USD ($10^{-6}$) precision via `app/core/provider/pricing.py`.
- After each case completes, actual cost is added to `run.actual_cost_usd`.
- Verified via `test_runner_budget_cap_enforcement`:
  - Run configured with `max_budget_usd = Decimal("0.000001")`.
  - Case 0 incurs `$0.05` actual cost, crossing the cap.
  - The circuit breaker triggers immediately:
    - Cases 1 and 2 are marked `CANCELLED` with `failure_code = "BUDGET_EXCEEDED"`.
    - Parent run transitions to `COMPLETED_WITH_FAILURES` with `failure_code = "BUDGET_EXCEEDED"` and diagnostic summary: `Financial budget cap exceeded: accumulated spend reached $0.050000 USD (limit: $0.000001 USD).`

---

## 12. FAILURE RECOVERY

The runner handles failures at multiple levels without unhandled crashes:
- **Transient Network Outages:** HTTP 503 / 429 automatically retried with jittered exponential backoff up to `max_retries`. Case succeeds if any retry passes (`test_runner_provider_transient_retry_and_recovery`).
- **Non-Retryable Errors:** HTTP 401 Authentication or HTTP 400 Bad Request immediately aborts the case without retrying (`test_runner_provider_non_retryable_error`).
- **Ambiguous Network Drops:** Socket disconnects after payload transmission are classified as `AMBIGUOUS_TIMEOUT` and default to non-retryable to prevent duplicate billing.
- **Prompt Rendering Errors:** Isolated strictly to the failing case; all other test cases execute and evaluate normally (`test_runner_prompt_rendering_error_isolated_to_case`).

---

## 13. SQLITE TEST RESULTS

Full test suite execution on SQLite:
- **Passed:** 331 tests
- **Failed:** 0
- **Duration:** 13.4 seconds
- **Coverage:** Prompt registry, snapshot freezes, execution models, provider retry client, assertion engine, and execution runner end-to-end orchestration.

```
tests/test_execution_runner_e2e.py::test_runner_multi_case_success_end_to_end PASSED
tests/test_execution_runner_e2e.py::test_runner_assertion_failure_transitions_to_completed_with_failures PASSED
tests/test_execution_runner_e2e.py::test_runner_prompt_rendering_error_isolated_to_case PASSED
tests/test_execution_runner_e2e.py::test_runner_provider_non_retryable_error PASSED
tests/test_execution_runner_e2e.py::test_runner_provider_transient_retry_and_recovery PASSED
tests/test_execution_runner_e2e.py::test_runner_budget_cap_enforcement PASSED
tests/test_execution_runner_e2e.py::test_runner_cooperative_cancellation_pre_dispatch PASSED
tests/test_execution_runner_e2e.py::test_runner_preflight_rejection_draft_prompt PASSED
tests/test_execution_runner_e2e.py::test_runner_preflight_tampered_fingerprint_rejection PASSED
tests/test_execution_runner_e2e.py::test_runner_execution_on_terminal_run_rejected PASSED
tests/test_execution_runner_e2e.py::test_runner_bounded_concurrency_respected PASSED
tests/test_execution_runner_e2e.py::test_runner_mid_flight_cancellation_preserves_completed_cases PASSED
tests/test_execution_runner_e2e.py::test_runner_preflight_tampered_snapshot_fingerprint_rejection PASSED
tests/test_execution_runner_e2e.py::test_runner_default_assertions_and_case_overrides PASSED
```

---

## 14. POSTGRESQL TEST RESULTS

Live verification against real PostgreSQL 18.3 on port 5432 (`evalforge_prompt_test_p04`):
- **Passed:** 28 tests (+1 net new test `test_pg_execution_runner_end_to_end`)
- **Failed:** 0
- **Duration:** 3.32 seconds

```
tests/test_execution_postgresql_live.py::test_pg_execution_triggers_exist PASSED [ 10%]
tests/test_execution_postgresql_live.py::test_pg_terminal_execution_update_rejection PASSED [ 20%]
tests/test_execution_postgresql_live.py::test_pg_delete_referenced_prompt_version_rejection PASSED [ 30%]
tests/test_execution_postgresql_live.py::test_pg_delete_referenced_snapshot_rejection PASSED [ 40%]
tests/test_execution_postgresql_live.py::test_pg_exact_decimal_accounting_and_cost_recording PASSED [ 50%]
tests/test_execution_postgresql_live.py::test_pg_concurrent_budget_reservations PASSED [ 60%]
tests/test_execution_postgresql_live.py::test_pg_full_execution_hierarchy_and_lifecycle PASSED [ 70%]
tests/test_execution_postgresql_live.py::test_pg_provider_service_attempt_telemetry_recording PASSED [ 80%]
tests/test_execution_postgresql_live.py::test_pg_assertion_service_evaluation_and_persistence PASSED [ 90%]
tests/test_execution_postgresql_live.py::test_pg_execution_runner_end_to_end PASSED [100%]
```

---

## 15. NOT TESTED

1. **Distributed Queue Worker Infrastructure:** Distributed broker queuing (Celery, Redis, Temporal, RabbitMQ) is explicitly out of scope for Phase 3.4; in-process `asyncio.Semaphore` orchestration was validated.
2. **Billable Third-Party Network Endpoints:** Tests did not make live network calls against paid OpenAI, Anthropic, or Gemini APIs; all tests used `MockProviderAdapter` and `ResilientHttpClient` simulation fixtures to prevent external token expenditures.
3. **Frontend UI Dashboard:** Web UI visual components are scheduled for a future milestone.

---

## 16. KNOWN LIMITATIONS

1. **In-Process Memory Bounds:** The in-process `asyncio` task runner is designed for single-node execution. Scaling to thousands of concurrent distributed workers will require distributed workers (planned for Phase 4).
2. **Single Database Session Concurrency:** When running multiple cases within a single `AsyncSession`, database operations are synchronized with an async mutex lock to prevent driver protocol errors; for multi-process worker pools, separate database connection pools should be provisioned per worker.

---

## 17. EXACT TEST COMMANDS

To reproduce the verification results:

```bash
cd evalforge-prompt-testing

# 1. Run all SQLite and mock execution tests
.venv/bin/python -m pytest tests/test_execution_runner_e2e.py -v

# 2. Run live PostgreSQL 18.3 tests (requires running local PostgreSQL on port 5432)
RUN_POSTGRES_TESTS=1 .venv/bin/python -m pytest tests/test_execution_postgresql_live.py -v

# 3. Run complete test suite across both SQLite and PostgreSQL
RUN_POSTGRES_TESTS=1 .venv/bin/python -m pytest -v

# 4. Run Ruff linting and formatting verification
.venv/bin/python -m ruff check app tests
.venv/bin/python -m ruff format --check app tests
```

---

## 18. FINAL ACCEPTANCE DECISION

Phase 3.4 is **ACCEPTED**:
- Full end-to-end integration of Prompt Registry, Dataset Snapshots, Execution Persistence, Provider Abstraction, and Deterministic Assertion Engine is complete and empirically proven.
- Total test count expanded from 344 to **359 passed tests** (331 SQLite, 28 live PostgreSQL 18.3).
- Zero test failures, zero regressions, zero linter violations.
- Projects 01, 02, and 03 remained completely untouched.
- Ready to proceed to **Phase 3.5: Execution API Endpoints & Real Provider Adapters**.

