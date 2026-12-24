# EvalForge Project 04 — Phase 3.0
## Execution Data Model & Persistence Specification

**Repository:** `evalforge-prompt-testing`  
**Port:** `8003`  
**Role:** Senior Database Reliability Engineer and Backend Systems Architect  
**Status:** Architectural Specification & Design (Phase 3.0 — Design Only)  
**Date:** 2026-11-10  

---

## 1. Executive Summary

This document specifies the persistence schema, relational constraints, foreign-key invariants, and database-level immutability rules for **EvalForge Project 04 (Prompt Testing Framework)** execution runs.

The execution data model is engineered for:
1. **Multi-Attempt Auditability:** Preserving the complete diagnostic history of every HTTP request, network timeout, rate-limit backoff, and error response rather than recording only the final surviving attempt.
2. **Granular Assertion Breakdown:** Persisting individual evaluator outcomes per test case for precise diagnostic inspection and categorical regression analysis.
3. **Point-in-Time Traceability:** Binding execution records immutably to historical cryptographic fingerprints (`PROMPT_V2` and `DATASET_V2`).
4. **Resilient Transaction Isolation:** Per-case atomic commits that prevent loss of expensive LLM completions during mid-run failures or manual cancellations.

---

## 2. Entity Relationship Diagram

```mermaid
erDiagram
    PROMPT_VERSIONS ||--o{ EXECUTION_RUNS : "evaluated_against (RESTRICT)"
    SUITE_SNAPSHOTS ||--o{ EXECUTION_RUNS : "input_data_source (RESTRICT)"
    EXECUTION_RUNS ||--o{ EXECUTION_RUNS : "lineage (parent_run)"
    EXECUTION_RUNS ||--|{ EXECUTION_CASE_RESULTS : "contains (CASCADE)"
    EXECUTION_RUNS ||--o{ EXECUTION_EVENTS : "audit_log (CASCADE)"
    EXECUTION_CASE_RESULTS ||--|{ PROVIDER_ATTEMPTS : "records_attempts (CASCADE)"
    EXECUTION_CASE_RESULTS ||--o{ ASSERTION_RESULTS : "evaluates (CASCADE)"

    EXECUTION_RUNS {
        varchar(36) id PK "run_..."
        varchar(36) prompt_family_id
        varchar(36) prompt_version_id FK
        varchar(80) prompt_fingerprint
        varchar(20) prompt_fingerprint_version
        varchar(36) suite_id
        varchar(36) snapshot_id FK
        varchar(80) dataset_fingerprint
        varchar(20) dataset_fingerprint_version
        varchar(80) execution_fingerprint
        varchar(50) provider
        varchar(100) model_identifier
        jsonb execution_config
        jsonb assertion_config
        varchar(30) status "QUEUED|RUNNING|COMPLETED|..."
        integer case_count
        integer passed_case_count
        integer failed_case_count
        integer errored_case_count
        integer skipped_case_count
        bigint total_input_tokens
        bigint total_output_tokens
        integer total_latency_ms
        numeric estimated_cost_usd
        varchar(128) idempotency_key UK
        varchar(36) parent_execution_id FK
        text error_message
        timestamp_tz created_at
        timestamp_tz started_at
        timestamp_tz completed_at
    }

    EXECUTION_CASE_RESULTS {
        varchar(36) id PK "ecr_..."
        varchar(36) execution_run_id FK
        varchar(36) case_id
        integer order_index
        varchar(255) case_name
        jsonb rendered_messages
        text actual_output
        varchar(64) actual_output_hash
        varchar(20) status "PASSED|FAILED|ERROR|CANCELLED"
        integer latency_ms
        integer input_tokens
        integer output_tokens
        integer attempt_count
        text error_message
        timestamp_tz created_at
        timestamp_tz completed_at
    }

    PROVIDER_ATTEMPTS {
        varchar(36) id PK "att_..."
        varchar(36) execution_case_result_id FK
        integer attempt_number
        varchar(50) provider
        varchar(100) model_identifier
        varchar(30) status "SUCCESS|TIMEOUT|RATE_LIMIT|..."
        integer http_status_code
        varchar(100) provider_request_id
        text raw_response_preview
        integer input_tokens
        integer output_tokens
        integer latency_ms
        varchar(50) error_code
        text error_message
        boolean is_retryable
        timestamp_tz started_at
        timestamp_tz completed_at
    }

    ASSERTION_RESULTS {
        varchar(36) id PK "asr_..."
        varchar(36) execution_case_result_id FK
        varchar(50) evaluator_type
        varchar(100) assertion_name
        varchar(20) status "PASSED|FAILED|ERROR|SKIPPED"
        double_precision score "0.0 to 1.0"
        jsonb expected_value
        jsonb actual_value
        text message
        integer duration_ms
        timestamp_tz created_at
    }

    EXECUTION_EVENTS {
        varchar(36) id PK "evt_..."
        varchar(36) execution_run_id FK
        varchar(50) event_type
        jsonb payload
        timestamp_tz created_at
    }
```

---

## 3. Relational Schema Specifications

### 3.1 Table `execution_runs`
Stores the top-level execution entity, binding an immutable prompt version and a frozen suite snapshot.

```sql
CREATE TABLE execution_runs (
    id VARCHAR(36) PRIMARY KEY,
    prompt_family_id VARCHAR(36) NOT NULL,
    prompt_version_id VARCHAR(36) NOT NULL REFERENCES prompt_versions(id) ON DELETE RESTRICT,
    prompt_fingerprint VARCHAR(80) NOT NULL,
    prompt_fingerprint_version VARCHAR(20) NOT NULL DEFAULT 'PROMPT_V2',
    suite_id VARCHAR(36) NOT NULL,
    snapshot_id VARCHAR(36) NOT NULL REFERENCES suite_snapshots(id) ON DELETE RESTRICT,
    dataset_fingerprint VARCHAR(80) NOT NULL,
    dataset_fingerprint_version VARCHAR(20) NOT NULL DEFAULT 'DATASET_V2',
    execution_fingerprint VARCHAR(80) NOT NULL,
    provider VARCHAR(50) NOT NULL,
    model_identifier VARCHAR(100) NOT NULL,
    execution_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    assertion_config JSONB NOT NULL DEFAULT '{}'::jsonb,
    status VARCHAR(30) NOT NULL DEFAULT 'QUEUED',
    case_count INTEGER NOT NULL DEFAULT 0,
    passed_case_count INTEGER NOT NULL DEFAULT 0,
    failed_case_count INTEGER NOT NULL DEFAULT 0,
    errored_case_count INTEGER NOT NULL DEFAULT 0,
    skipped_case_count INTEGER NOT NULL DEFAULT 0,
    total_input_tokens BIGINT NOT NULL DEFAULT 0,
    total_output_tokens BIGINT NOT NULL DEFAULT 0,
    total_latency_ms INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd NUMERIC(10, 6) NOT NULL DEFAULT 0.000000,
    idempotency_key VARCHAR(128) UNIQUE,
    parent_execution_id VARCHAR(36) REFERENCES execution_runs(id) ON DELETE SET NULL,
    error_message TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    started_at TIMESTAMP WITH TIME ZONE,
    completed_at TIMESTAMP WITH TIME ZONE,

    CONSTRAINT chk_execution_run_status CHECK (
        status IN ('QUEUED', 'RUNNING', 'COMPLETED', 'COMPLETED_WITH_FAILURES', 'FAILED', 'CANCELLED')
    ),
    CONSTRAINT chk_execution_run_counters CHECK (
        case_count >= 0 AND passed_case_count >= 0 AND failed_case_count >= 0 AND errored_case_count >= 0
    )
);

CREATE INDEX idx_execution_runs_prompt_ver ON execution_runs(prompt_version_id);
CREATE INDEX idx_execution_runs_snapshot ON execution_runs(snapshot_id);
CREATE INDEX idx_execution_runs_status ON execution_runs(status);
CREATE INDEX idx_execution_runs_created_at ON execution_runs(created_at DESC);
CREATE INDEX idx_execution_runs_fingerprint ON execution_runs(execution_fingerprint);
```

### 3.2 Table `execution_case_results`
Stores the execution outcome and response payload for each individual test case in the snapshot.

```sql
CREATE TABLE execution_case_results (
    id VARCHAR(36) PRIMARY KEY,
    execution_run_id VARCHAR(36) NOT NULL REFERENCES execution_runs(id) ON DELETE CASCADE,
    case_id VARCHAR(36) NOT NULL,
    order_index INTEGER NOT NULL,
    case_name VARCHAR(255) NOT NULL,
    rendered_messages JSONB NOT NULL,
    actual_output TEXT,
    actual_output_hash VARCHAR(64),
    status VARCHAR(20) NOT NULL,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    attempt_count INTEGER NOT NULL DEFAULT 1,
    error_message TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP WITH TIME ZONE,

    CONSTRAINT uq_run_case UNIQUE (execution_run_id, case_id),
    CONSTRAINT chk_case_status CHECK (
        status IN ('PASSED', 'FAILED', 'ERROR', 'CANCELLED')
    )
);

CREATE INDEX idx_ecr_run_order ON execution_case_results(execution_run_id, order_index);
CREATE INDEX idx_ecr_case_id ON execution_case_results(case_id);
CREATE INDEX idx_ecr_status ON execution_case_results(status);
```

### 3.3 Table `provider_attempts`
Captures every individual network attempt made to the LLM provider, providing full visibility into transient 429s, gateway timeouts, and retry behavior.

```sql
CREATE TABLE provider_attempts (
    id VARCHAR(36) PRIMARY KEY,
    execution_case_result_id VARCHAR(36) NOT NULL REFERENCES execution_case_results(id) ON DELETE CASCADE,
    attempt_number INTEGER NOT NULL,
    provider VARCHAR(50) NOT NULL,
    model_identifier VARCHAR(100) NOT NULL,
    status VARCHAR(30) NOT NULL,
    http_status_code INTEGER,
    provider_request_id VARCHAR(100),
    raw_response_preview TEXT,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    error_code VARCHAR(50),
    error_message TEXT,
    is_retryable BOOLEAN NOT NULL DEFAULT FALSE,
    started_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP WITH TIME ZONE,

    CONSTRAINT uq_case_attempt UNIQUE (execution_case_result_id, attempt_number),
    CONSTRAINT chk_attempt_status CHECK (
        status IN ('SUCCESS', 'TIMEOUT', 'RATE_LIMIT', 'AMBIGUOUS_TIMEOUT', 'BAD_REQUEST', 'AUTH_ERROR', 'SERVER_ERROR')
    )
);

CREATE INDEX idx_attempts_case_res ON provider_attempts(execution_case_result_id);
```

### 3.4 Table `assertion_results`
Stores the evaluation result for each assertion declared for a test case.

```sql
CREATE TABLE assertion_results (
    id VARCHAR(36) PRIMARY KEY,
    execution_case_result_id VARCHAR(36) NOT NULL REFERENCES execution_case_results(id) ON DELETE CASCADE,
    evaluator_type VARCHAR(50) NOT NULL,
    assertion_name VARCHAR(100) NOT NULL,
    status VARCHAR(20) NOT NULL,
    score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    expected_value JSONB,
    actual_value JSONB,
    message TEXT,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT chk_assertion_status CHECK (
        status IN ('PASSED', 'FAILED', 'ERROR', 'SKIPPED')
    ),
    CONSTRAINT chk_assertion_score CHECK (
        score >= 0.0 AND score <= 1.0
    )
);

CREATE INDEX idx_asr_case_res ON assertion_results(execution_case_result_id);
CREATE INDEX idx_asr_evaluator ON assertion_results(evaluator_type);
```

### 3.5 Table `execution_events`
Chronological operational audit log tracking state transitions and system milestones.

```sql
CREATE TABLE execution_events (
    id VARCHAR(36) PRIMARY KEY,
    execution_run_id VARCHAR(36) NOT NULL REFERENCES execution_runs(id) ON DELETE CASCADE,
    event_type VARCHAR(50) NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_events_run ON execution_events(execution_run_id, created_at);
```

---

## 4. Database Immutability & Trigger Protections

Similar to the immutability triggers verified in Phase 1.1 and Phase 2.1, terminal execution records must be protected from accidental or malicious in-place modifications.

### 4.1 PostgreSQL Immutability Trigger
```sql
CREATE OR REPLACE FUNCTION trg_execution_runs_terminal_immutable()
RETURNS TRIGGER AS $$
BEGIN
    -- If already in a terminal state, disallow UPDATE
    IF OLD.status IN ('COMPLETED', 'COMPLETED_WITH_FAILURES', 'FAILED', 'CANCELLED') THEN
        RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: ExecutionRun % is in terminal state % and cannot be modified.',
            OLD.id, OLD.status;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_execution_runs_immutable_update
BEFORE UPDATE ON execution_runs
FOR EACH ROW
EXECUTE FUNCTION trg_execution_runs_terminal_immutable();
```

### 4.2 Restrictive Foreign Key Rules
- `ON DELETE RESTRICT` is enforced on `prompt_version_id` and `snapshot_id`.
- A user cannot delete a `PromptVersion` or a `SuiteSnapshot` that is referenced by any historical `ExecutionRun`. This guarantees that historical audit trails remain permanently resolvable.

---

## 5. Transaction Isolation & Boundary Architecture

To avoid blocking database connections during long LLM inferences (which may take 10–60 seconds per case), database transaction boundaries are explicitly separated from provider network I/O:

```mermaid
sequenceDiagram
    participant Worker
    participant Provider as LLM Provider (External)
    participant DB as Database Session

    Note over Worker,DB: Phase 1: Intake & Scheduling
    Worker->>DB: BEGIN TX 1
    Worker->>DB: INSERT INTO execution_runs (status='RUNNING', ...)
    Worker->>DB: COMMIT TX 1

    Note over Worker,Provider: Phase 2: Provider Invocation (No DB Connection Held)
    Worker->>Provider: POST /chat/completions (async wait 4.2s)
    Provider-->>Worker: HTTP 200 OK (Response Text + Tokens)

    Note over Worker,DB: Phase 3: Case Result Persistence
    Worker->>DB: BEGIN TX 2
    Worker->>DB: INSERT INTO execution_case_results (...)
    Worker->>DB: INSERT INTO provider_attempts (...)
    Worker->>DB: INSERT INTO assertion_results (...)
    Worker->>DB: COMMIT TX 2

    Note over Worker,DB: Phase 4: Final Aggregation
    Worker->>DB: BEGIN TX 3
    Worker->>DB: UPDATE execution_runs SET status='COMPLETED', ...
    Worker->>DB: COMMIT TX 3
```

**Key Architectural Invariant:**
No database transaction is kept open while awaiting external HTTP provider responses. Connections are checked out of the async pool only during initial record insertion, per-case result persistence, and final summary finalization.

