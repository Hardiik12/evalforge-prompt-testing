# EvalForge Project 04 — Phase 3.1: Execution Data Model & Persistence Infrastructure Report

**Author:** Principal LLM Evaluation Architect, Senior Backend Systems Engineer & Database Reliability Auditor  
**Date:** 2026-11-10  
**Repository:** `evalforge-prompt-testing`  
**Milestone:** Phase 3.1 — Execution Data Model & Persistence Infrastructure  
**Baseline Test Count:** 194 passing tests (176 SQLite, 18 live PostgreSQL 18.3)  
**Final Test Count:** 242 passing tests (217 SQLite, 25 live PostgreSQL 18.3) — +48 net new tests, 0 failures, 0 regressions  

---

## 1. IMPLEMENTED

Phase 3.1 establishes the enterprise-grade execution persistence foundation specified in Phase 3.0. The framework transitions from a prompt and test-case catalog into an execution and auditing system.

### 1.1 SQLAlchemy Core Models (`app/db/models/execution.py`)
Five database models were implemented:

1. **`ExecutionRun` (`execution_runs`)**:
   - **Identity & Lineage:** `id` (`run_` prefix, 36 chars), self-referential `parent_execution_id` (`ON DELETE SET NULL`), `prompt_family_id` (`ON DELETE RESTRICT`), `prompt_version_id` (`ON DELETE RESTRICT`), `suite_id`, `snapshot_id` (`ON DELETE RESTRICT`).
   - **Cryptographic Provenance:** `prompt_fingerprint` (V1/V2), `prompt_fingerprint_version`, `dataset_fingerprint` (V1/V2), `dataset_fingerprint_version`, and composite `execution_fingerprint` (`EXEC_V1:...`).
   - **Provider & Model Configuration:** `provider`, `model`, `execution_config` (JSON), `assertion_config` (JSON).
   - **State Machine:** `status` (`QUEUED`, `RUNNING`, `COMPLETED`, `COMPLETED_WITH_FAILURES`, `FAILED`, `CANCELLED`).
   - **Exact Financial Accounting:** `max_budget_usd` (`Numeric(10, 6)`), `reserved_budget_usd` (`Numeric(10, 6)`), `actual_cost_usd` (`Numeric(10, 6)`).
   - **Token Accounting & Properties:** `total_input_tokens`, `total_output_tokens`, `@property total_tokens`.
   - **Timestamps & Diagnostics:** `created_at`, `started_at`, `completed_at`, `cancellation_requested_at`, `failure_code`, `failure_summary`.
   - **Immutability Enforcement:** SQLAlchemy `@event.listens_for(ExecutionRun, "before_update")` hook rejects in-memory mutation attempts on terminal runs.

2. **`ExecutionCaseResult` (`execution_case_results`)**:
   - Primary key `id` (`ecr_` prefix), `execution_run_id` (`ON DELETE CASCADE`), `test_case_source_id`, `case_order`.
   - Deterministic input: `rendered_prompt` (JSON).
   - Outcome fields: `status` (`QUEUED`, `RUNNING`, `SUCCESS`, `ASSERTION_FAILED`, `PROVIDER_ERROR`, `SKIPPED`, `CANCELLED`), `response_content` (Text), `input_tokens`, `output_tokens`, `@property total_tokens`, `latency_ms`, `estimated_cost_usd`, `actual_cost_usd`, `failure_code`, `failure_summary`.
   - Unique constraint: `uq_run_case_source` on `(execution_run_id, test_case_source_id)`.

3. **`ProviderAttempt` (`provider_attempts`)**:
   - Primary key `id` (`att_` prefix), `execution_case_result_id` (`ON DELETE CASCADE`), `attempt_number`, `provider`, `model`.
   - Audit telemetry: `status`, `http_status`, `error_category`, `error_message`, `retryable` (Boolean), `ambiguous_outcome` (Boolean), `latency_ms`, token counters, cost fields, `request_payload` (JSON), `response_payload` (JSON).
   - Unique constraint: `uq_case_attempt_num` on `(execution_case_result_id, attempt_number)`.

4. **`AssertionResult` (`assertion_results`)**:
   - Primary key `id` (`asr_` prefix), `execution_case_result_id` (`ON DELETE CASCADE`), `assertion_type`, `assertion_specification` (JSON), `status` (`PASSED`, `FAILED`, `ERROR`, `SKIPPED`), `score` (Float), `expected_value` (JSON), `actual_value` (JSON), `failure_message` (Text), `execution_duration_ms`.

5. **`ExecutionEvent` (`execution_events`)**:
   - Primary key `id` (`evt_` prefix), `execution_run_id` (`ON DELETE CASCADE`), optional `execution_case_result_id` (`ON DELETE CASCADE`), `event_type`, `event_data` (JSON), `created_at`.
   - Secret scanning hook: executes `validate_no_secrets_in_fields` before persistence, guaranteeing zero token/credential leakage in audit logs.

### 1.2 Alembic Migration `004_execution` (`alembic/versions/004_execution_persistence.py`)
- Down-revision: `003_dataset`.
- Tables created: `execution_runs`, `execution_case_results`, `provider_attempts`, `assertion_results`, `execution_events`.
- Triggers created on SQLite:
  - `trg_prevent_execution_run_terminal_update`: rejects SQL `UPDATE` on terminal runs.
  - `trg_prevent_prompt_version_delete_with_executions`: blocks deletion of prompt versions referenced by historical runs.
  - `trg_prevent_suite_snapshot_delete_with_executions`: blocks deletion of suite snapshots referenced by historical runs.
- Triggers created on PostgreSQL 15+:
  - `trg_execution_runs_terminal_update` via `fn_prevent_execution_run_terminal_update()`.
  - `trg_prompt_versions_execution_delete` via `fn_prevent_prompt_version_delete_with_executions()`.
  - `trg_suite_snapshots_execution_delete` via `fn_prevent_suite_snapshot_delete_with_executions()`.

### 1.3 Service Layer (`app/services/execution_service.py`)
- `create_execution_run`: Validates prompt version is `PUBLISHED`, verifies `PROMPT_V1`/`PROMPT_V2` fingerprint against recomputed digest, verifies snapshot is non-empty and verified, validates variable contract across all snapshot test cases, computes `EXEC_V1:...` composite fingerprint, records `RUN_QUEUED` audit event.
- `transition_execution_status`: Enforces strict state machine (`QUEUED` $\to$ `RUNNING`/`CANCELLED`; `RUNNING` $\to$ `COMPLETED`/`COMPLETED_WITH_FAILURES`/`FAILED`/`CANCELLED`). Terminal state updates rejected with `ExecutionImmutabilityViolationError`.
- `reserve_budget`: Enforces `max_budget_usd` cap atomically via SQL check-and-increment (`WHERE reserved_budget_usd + amount <= max_budget_usd`). Raises `BudgetExceededError` on overrun.
- `record_cost`: Atomically adds `actual_cost_usd`, releases `reserved_budget_usd`, and accumulates token counters.
- Sub-entity CRUD: `create_case_result`, `update_case_result`, `create_provider_attempt`, `create_assertion_result`, `create_execution_event` (with credential protection).

### 1.4 REST API Endpoints (`app/api/v1/executions.py`)
Mounted under `/api/v1/executions`:
- `POST /api/v1/executions` (201 Created)
- `GET /api/v1/executions/{id}` (200 OK)
- `GET /api/v1/executions` (200 OK)
- `POST /api/v1/executions/{id}/transitions` (200 OK, 409 Conflict)
- `POST /api/v1/executions/{id}/budget/reserve` (200 OK, 422 Unprocessable)
- `POST /api/v1/executions/{id}/budget/record-cost` (200 OK)
- `POST /api/v1/executions/{id}/cases` (201 Created)
- `GET /api/v1/executions/{id}/cases` (200 OK)
- `PATCH /api/v1/executions/cases/{case_id}` (200 OK)
- `POST /api/v1/executions/cases/{case_id}/attempts` (201 Created)
- `GET /api/v1/executions/cases/{case_id}/attempts` (200 OK)
- `POST /api/v1/executions/cases/{case_id}/assertions` (201 Created)
- `GET /api/v1/executions/cases/{case_id}/assertions` (200 OK)
- `POST /api/v1/executions/{id}/events` (201 Created, 422 on credentials)
- `GET /api/v1/executions/{id}/events` (200 OK)

---

## 2. SQLITE TEST RESULTS

- **Command:** `.venv/bin/python -m pytest tests -k "not postgresql"`
- **Result:** **217 passed, 25 deselected in 12.43s (100% pass rate)**
- **Breakdown:**
  - Baseline Prompt & Dataset Tests: 176 passed
  - Execution Models & Schemas: 8 passed (`test_execution_models_and_schemas.py`)
  - Execution Service & Lifecycle: 12 passed (`test_execution_service_and_lifecycle.py`)
  - Budget Accounting & Micro-cents: 9 passed (`test_execution_budget_accounting.py`)
  - Immutability Triggers & Cascades: 7 passed (`test_execution_immutability_and_triggers.py`)
  - Execution Persistence REST API: 5 passed (`test_execution_api.py`)

---

## 3. POSTGRESQL TEST RESULTS

- **Database:** PostgreSQL 18.0.3 Homebrew on port 5432 (`postgresql+asyncpg://hardik@127.0.0.1:5432/evalforge_prompt_test_p04`)
- **Command:** `.venv/bin/python -m pytest tests/test_postgresql_live_validation.py tests/test_dataset_postgresql_live.py tests/test_execution_postgresql_live.py -v`
- **Result:** **25 passed in 4.18s (100% pass rate)**
- **Breakdown:**
  - `test_postgresql_live_validation.py`: 7 passed (Prompt registry triggers, concurrent publishing, unique constraints)
  - `test_dataset_postgresql_live.py`: 11 passed (Dataset snapshot triggers, membership races, provenance manifests)
  - `test_execution_postgresql_live.py`: 7 passed:
    1. `test_pg_execution_triggers_exist`: Verifies `trg_execution_runs_terminal_update`, `trg_prompt_versions_execution_delete`, `trg_suite_snapshots_execution_delete` exist in PostgreSQL `information_schema.triggers`.
    2. `test_pg_terminal_execution_update_rejection`: Rejects raw SQL `UPDATE` on terminal execution run via PL/pgSQL trigger.
    3. `test_pg_delete_referenced_prompt_version_rejection`: Rejects raw SQL `DELETE` on prompt version referenced by an execution run.
    4. `test_pg_delete_referenced_snapshot_rejection`: Rejects raw SQL `DELETE` on suite snapshot referenced by an execution run.
    5. `test_pg_exact_decimal_accounting_and_cost_recording`: Confirms `Numeric(10, 6)` arithmetic without float drift in PostgreSQL.
    6. `test_pg_concurrent_budget_reservations`: Proves atomic reservation race conditions across independent `asyncpg` sessions.
    7. `test_pg_full_execution_hierarchy_and_lifecycle`: Confirms full end-to-end execution persistence and lifecycle on PostgreSQL.

---

## 4. MIGRATION RESULTS

- **Alembic Revision:** `004_execution`
- **Down Revision:** `003_dataset`
- **Verification on SQLite:** `alembic upgrade head` completed cleanly; `alembic downgrade -1` followed by upgrade verified.
- **Verification on PostgreSQL 18.3:**
  ```text
  INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
  INFO  [alembic.runtime.migration] Will assume transactional DDL.
  004_execution (head)
  ```
- Triggers, constraints, and indexes verified in PostgreSQL system catalogs (`information_schema.triggers`, `pg_constraint`, `pg_indexes`).

---

## 5. STATE TRANSITION TESTS

| From State | Allowed Target States | Disallowed Target States |
| :--- | :--- | :--- |
| **`QUEUED`** | `RUNNING`, `CANCELLED` | `COMPLETED`, `COMPLETED_WITH_FAILURES`, `FAILED` |
| **`RUNNING`** | `COMPLETED`, `COMPLETED_WITH_FAILURES`, `FAILED`, `CANCELLED` | `QUEUED` |
| **`COMPLETED`** | *None (Terminal)* | Any state change blocked by trigger & ORM listener |
| **`COMPLETED_WITH_FAILURES`** | *None (Terminal)* | Any state change blocked by trigger & ORM listener |
| **`FAILED`** | *None (Terminal)* | Any state change blocked by trigger & ORM listener |
| **`CANCELLED`** | *None (Terminal)* | Any state change blocked by trigger & ORM listener |

Tested and verified:
- Timestamp stamping: `started_at` populated on transition to `RUNNING`; `completed_at` populated on all terminal states.
- Failure diagnostic stamping: `failure_code` and `failure_summary` recorded on `FAILED`, `COMPLETED_WITH_FAILURES`, or `CANCELLED`.
- Collision protection: Atomic conditional SQL updates verify `rowcount > 0`, raising `InvalidStateTransitionError` if state changed concurrently.

---

## 6. FOREIGN KEY TESTS

- **`ExecutionCaseResult` $\to$ `ExecutionRun`:** `ON DELETE CASCADE` verified.
- **`ProviderAttempt` $\to$ `ExecutionCaseResult`:** `ON DELETE CASCADE` verified.
- **`AssertionResult` $\to$ `ExecutionCaseResult`:** `ON DELETE CASCADE` verified.
- **`ExecutionEvent` $\to$ `ExecutionRun`:** `ON DELETE CASCADE` verified.
- **`ExecutionRun` $\to$ `PromptVersion`:** `ON DELETE RESTRICT` verified; database trigger actively blocks deletion with informative `IMMUTABILITY_VIOLATION` error.
- **`ExecutionRun` $\to$ `SuiteSnapshot`:** `ON DELETE RESTRICT` verified; database trigger actively blocks deletion with informative `IMMUTABILITY_VIOLATION` error.
- **`ExecutionRun.parent_execution_id` $\to$ `ExecutionRun`:** `ON DELETE SET NULL` verified; deleting parent execution preserves child run with `parent_execution_id=NULL`.

---

## 7. BUDGET ACCOUNTING TESTS

- **Exact `Decimal` Arithmetic:** Verified that micro-cent operations (`0.000001`, `0.123456`) retain exact precision without floating-point inaccuracies.
- **Reservation Cap:** With `max_budget_usd = Decimal("1.000000")`, reserving `0.800000` succeeds; reserving another `0.250000` fails with `BudgetExceededError` and leaves reserved budget at `0.800000`.
- **Exact Boundary:** Reserving `0.200000` to hit exactly `1.000000` succeeds; reserving `0.000001` further raises `BudgetExceededError`.
- **Uncapped Execution:** Runs with `max_budget_usd=None` permit arbitrary reservations without cap check.
- **Cost Recording & Release:** Recording cost increments `actual_cost_usd`, decrements `reserved_budget_usd`, and accumulates token counters. Releasing more than reserved clamps safely at `0.000000`.
- **Concurrency Protection:** Concurrent parallel reservations competing for remaining budget in separate asyncpg database transactions enforce that exactly one request succeeds and the other fails, with the sum never exceeding `max_budget_usd`.

---

## 8. NOT TESTED (DELIBERATELY OUT OF SCOPE FOR PHASE 3.1)

1. **Actual Provider HTTP Calls:** Mocking or connecting to OpenAI/Anthropic network APIs is reserved for Phase 3.2 (Provider Adapters & Resilient Network Client).
2. **Execution Runner Loops:** Background worker polling, task queues, and async batching are reserved for Phase 3.3.
3. **Assertion Evaluator Logic:** Semantic similarity algorithms, regex evaluators, and LLM judge scoring belong to Phase 3.4.
4. **Retry Orchestration:** Backoff timing and transient error retries belong to Phase 3.2/3.3.
5. **Cross-Project Integration:** Projects 01, 02, and 03 remain strictly isolated.

---

## 9. KNOWN LIMITATIONS

1. **In-Memory SQLite Schema Fixtures:** Hand-crafted SQLite tables in legacy test fixtures (`test_sqlite_independent_connection.py`) require table definition synchronization when new tables are added across milestones.
2. **PostgreSQL Network Isolation in Sandbox:** Live PostgreSQL tests require network loopback access to port 5432, which runs cleanly outside sandbox isolation (`BypassSandbox: true`).
3. **No Runner Dispatch in API:** Calling `POST /api/v1/executions` persists the record in `QUEUED` status; execution dispatching will be attached in Phase 3.3.

---

## 10. EXACT TEST COMMANDS

### Linting & Static Analysis
```bash
evalforge-prompt-testing/.venv/bin/python -m ruff check evalforge-prompt-testing/app evalforge-prompt-testing/tests
```

### Full SQLite Test Suite (217 tests)
```bash
evalforge-prompt-testing/.venv/bin/python -m pytest evalforge-prompt-testing/tests -k "not postgresql" -v
```

### Live PostgreSQL Test Suite (25 tests)
```bash
evalforge-prompt-testing/.venv/bin/python -m pytest \
  evalforge-prompt-testing/tests/test_postgresql_live_validation.py \
  evalforge-prompt-testing/tests/test_dataset_postgresql_live.py \
  evalforge-prompt-testing/tests/test_execution_postgresql_live.py -v
```

### Complete Unified Test Suite (242 tests)
```bash
evalforge-prompt-testing/.venv/bin/python -m pytest evalforge-prompt-testing/tests -v
```

---

## 11. FINAL ACCEPTANCE DECISION

**STATUS: ACCEPTED UNCONDITIONALLY**

Phase 3.1 satisfies all architectural, cryptographic, database reliability, and governance requirements:
1. Five execution database models are fully persisted with proper constraints, indexes, and cascades.
2. Immutability of terminal runs and deletion restrictions on referenced prompts and snapshots are enforced by database-level triggers on both SQLite and PostgreSQL 18.3.
3. Financial accounting utilizes exact 6-decimal `Numeric` precision with atomic reservation and concurrency race protection.
4. Token scanning blocks secrets from persisting into execution audit logs.
5. 242 tests pass with 0 failures, 0 regressions, and 0 Ruff violations.

Project 04 is verified and ready for **Phase 3.2: Provider Abstraction & Resilient Network Client**.

