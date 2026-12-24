# EvalForge Project 04 — Prompt Testing Framework
## Relational Data Model & Storage Architecture (Phase 0)

**Author:** Principal LLM Evaluation Architect & Database Reliability Engineer  
**System Name:** `evalforge-prompt-testing` (Project 04)  
**Status:** Canonical Data Model Specification (Phase 0 — Design Only)  
**Target Engines:** PostgreSQL 15+ (Production/Canonical), SQLite 3.38+ (Local Development & Unit Tests)  
**ORM / Migration Framework:** SQLAlchemy 2.0 (Async/Sync) with Alembic  

---

## 1. Storage Architecture Overview

The persistence layer is designed to support:
1. **Immutable Published Artifacts:** Once a prompt version is `PUBLISHED` or a test suite `SNAPSHOT` is taken, its contents, variable contracts, and fingerprints cannot be modified.
2. **High-Fidelity Execution Traces:** Full capture of rendered prompt messages, raw model completions, provider telemetry, latency, and granular assertion outcomes.
3. **Paired Regression Tracking:** First-class entities tracking differential outcomes, transition matrices, and statistical metrics across paired prompt runs.
4. **Dual Engine Support:** Strict adherence to cross-compatible SQL data types: `JSONB` on PostgreSQL (mapped to JSON text on SQLite), standard UUID/ULID string primary keys, and UTC ISO-8601 timestamps.

---

## 2. Entity-Relationship Diagram

```mermaid
erDiagram
    PROMPT_FAMILY ||--o{ PROMPT_VERSION : contains
    TEST_SUITE ||--o{ TEST_CASE : contains
    TEST_SUITE ||--o{ SUITE_SNAPSHOT : snapshots
    TEST_CASE ||--o{ ASSERTION_CONFIG : defines

    PROMPT_VERSION ||--o{ TEST_RUN : evaluates
    SUITE_SNAPSHOT ||--o{ TEST_RUN : executes_against
    
    TEST_RUN ||--o{ TEST_CASE_RESULT : records
    TEST_CASE ||--o{ TEST_CASE_RESULT : evaluated_in
    TEST_CASE_RESULT ||--o{ ASSERTION_RESULT : produces

    TEST_RUN ||--o{ REGRESSION_COMPARISON : baseline_for
    TEST_RUN ||--o{ REGRESSION_COMPARISON : candidate_for

    QUALITY_GATE_POLICY ||--o{ QUALITY_GATE_EVALUATION : governs
    TEST_RUN ||--o{ QUALITY_GATE_EVALUATION : evaluated_by
    REGRESSION_COMPARISON ||--o{ QUALITY_GATE_EVALUATION : evaluated_by

    PROMPT_FAMILY {
        string id PK "pmt_..."
        string slug UK
        string name
        string description
        json tags
        datetime created_at
        datetime updated_at
    }

    PROMPT_VERSION {
        string id PK "ver_..."
        string prompt_family_id FK
        string version_number "e.g. 1.0.0"
        string status "DRAFT | PUBLISHED | DEPRECATED"
        string prompt_fingerprint "SHA-256 (64-char)"
        json messages_template "Role & Template strings"
        json variable_definitions "Typed variable schema"
        string change_summary
        datetime created_at
        datetime published_at
    }

    TEST_SUITE {
        string id PK "ste_..."
        string slug UK
        string name
        string description
        json tags
        datetime created_at
        datetime updated_at
    }

    TEST_CASE {
        string id PK "cas_..."
        string test_suite_id FK
        string case_key UK "Unique within suite"
        string description
        json input_variables "Variable value map"
        string expected_output "Optional reference text"
        string criticality "CRITICAL | NORMAL"
        json tags
        boolean is_active
        datetime created_at
        datetime updated_at
    }

    SUITE_SNAPSHOT {
        string id PK "snp_..."
        string test_suite_id FK
        string snapshot_version "e.g. 1.0.0"
        string snapshot_fingerprint "Composite SHA-256"
        integer total_cases
        json cases_data "Frozen array of test case JSON"
        datetime created_at
    }

    ASSERTION_CONFIG {
        string id PK "ast_..."
        string test_case_id FK
        string evaluator_type "exact_match | contains | regex | json_schema | semantic"
        json config "Evaluator parameters"
        float weight
        boolean is_blocking
    }

    TEST_RUN {
        string id PK "run_..."
        string prompt_version_id FK
        string snapshot_id FK
        string provider_name "openai | mock | anthropic"
        string model_name "gpt-4o-mini"
        json sampling_params "temp, seed, max_tokens"
        string status "PENDING | RUNNING | COMPLETED | FAILED | CANCELLED"
        integer total_cases
        integer passed_cases
        integer failed_cases
        integer errored_cases
        float pass_rate
        float total_cost_usd
        integer total_duration_ms
        string idempotency_key UK
        datetime created_at
        datetime completed_at
    }

    TEST_CASE_RESULT {
        string id PK "res_..."
        string test_run_id FK
        string test_case_id FK
        string case_key
        string status "PASSED | FAILED | ERROR"
        json rendered_messages "Rendered prompt messages"
        string raw_response_text "Raw model completion"
        json provider_usage "prompt/completion tokens"
        integer latency_ms
        string failure_reason
        datetime created_at
    }

    ASSERTION_RESULT {
        string id PK "asr_..."
        string test_case_result_id FK
        string evaluator_type
        string status "PASSED | FAILED | ERROR"
        float score
        string diagnostic_message
        json details
        datetime evaluated_at
    }

    REGRESSION_COMPARISON {
        string id PK "cmp_..."
        string baseline_run_id FK
        string candidate_run_id FK
        float pass_rate_delta
        integer newly_failing_count
        integer newly_passing_count
        integer persistent_failures_count
        float mcnemar_statistic
        float mcnemar_p_value
        boolean is_statistically_significant
        string evaluation_mode "STATISTICALLY_SUPPORTED | DESCRIPTIVE_ONLY"
        json drift_metrics "token length ratio, latency delta"
        datetime created_at
    }

    QUALITY_GATE_POLICY {
        string id PK "pol_..."
        string name UK
        float min_pass_rate
        integer max_critical_failures
        integer max_regression_tolerance
        float max_latency_increase_percent
        json required_assertion_types
        datetime created_at
    }

    QUALITY_GATE_EVALUATION {
        string id PK "qge_..."
        string policy_id FK
        string test_run_id FK
        string comparison_id FK
        string outcome "PASS | FAIL | INCONCLUSIVE"
        string decision_rationale
        json rule_evaluations "Array of individual rule evaluations"
        datetime evaluated_at
    }
```

---

## 3. Relational Table Specifications

### 3.1 Table: `prompt_families`
Stores top-level prompt groupings.

```sql
CREATE TABLE prompt_families (
    id VARCHAR(36) PRIMARY KEY, -- ULID / Prefixed UUID: pmt_...
    slug VARCHAR(128) NOT NULL UNIQUE,
    name VARCHAR(255) NOT NULL,
    description TEXT,
    tags JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_prompt_families_slug ON prompt_families(slug);
```

---

### 3.2 Table: `prompt_versions`
Stores versioned prompt templates and variable schemas.

```sql
CREATE TABLE prompt_versions (
    id VARCHAR(36) PRIMARY KEY, -- ver_...
    prompt_family_id VARCHAR(36) NOT NULL REFERENCES prompt_families(id) ON DELETE CASCADE,
    version_number VARCHAR(32) NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'DRAFT', -- DRAFT, PUBLISHED, DEPRECATED
    prompt_fingerprint CHAR(64) NOT NULL, -- SHA-256 of canonical template + variables
    messages_template JSONB NOT NULL, -- Array of {role, template}
    variable_definitions JSONB NOT NULL, -- Array of {name, type, is_required, default, description}
    change_summary TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    published_at TIMESTAMP WITH TIME ZONE,
    CONSTRAINT uq_family_version UNIQUE (prompt_family_id, version_number)
);

CREATE INDEX idx_prompt_versions_family ON prompt_versions(prompt_family_id);
CREATE INDEX idx_prompt_versions_fingerprint ON prompt_versions(prompt_fingerprint);
```

---

### 3.3 Table: `test_suites`
Groups test cases targeting a domain or feature.

```sql
CREATE TABLE test_suites (
    id VARCHAR(36) PRIMARY KEY, -- ste_...
    slug VARCHAR(128) NOT NULL UNIQUE,
    name VARCHAR(255) NOT NULL,
    description TEXT,
    tags JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_test_suites_slug ON test_suites(slug);
```

---

### 3.4 Table: `test_cases`
Individual input scenarios and target expectations.

```sql
CREATE TABLE test_cases (
    id VARCHAR(36) PRIMARY KEY, -- cas_...
    test_suite_id VARCHAR(36) NOT NULL REFERENCES test_suites(id) ON DELETE CASCADE,
    case_key VARCHAR(128) NOT NULL,
    description TEXT,
    input_variables JSONB NOT NULL, -- Key-value map of variable values
    expected_output TEXT,
    criticality VARCHAR(16) NOT NULL DEFAULT 'NORMAL', -- CRITICAL, NORMAL
    tags JSONB DEFAULT '[]'::jsonb,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_suite_case_key UNIQUE (test_suite_id, case_key)
);

CREATE INDEX idx_test_cases_suite ON test_cases(test_suite_id);
CREATE INDEX idx_test_cases_criticality ON test_cases(criticality);
```

---

### 3.5 Table: `suite_snapshots`
Immutable dataset snapshots used for repeatable test execution.

```sql
CREATE TABLE suite_snapshots (
    id VARCHAR(36) PRIMARY KEY, -- snp_...
    test_suite_id VARCHAR(36) NOT NULL REFERENCES test_suites(id) ON DELETE RESTRICT,
    snapshot_version VARCHAR(32) NOT NULL,
    snapshot_fingerprint CHAR(64) NOT NULL, -- Composite SHA-256 across all cases
    total_cases INTEGER NOT NULL,
    cases_data JSONB NOT NULL, -- Frozen serialized array of active test cases + assertions
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_suite_snapshot_version UNIQUE (test_suite_id, snapshot_version)
);

CREATE INDEX idx_suite_snapshots_suite ON suite_snapshots(test_suite_id);
CREATE INDEX idx_suite_snapshots_fingerprint ON suite_snapshots(snapshot_fingerprint);
```

---

### 3.6 Table: `assertion_configs`
Configured acceptance criteria for test cases.

```sql
CREATE TABLE assertion_configs (
    id VARCHAR(36) PRIMARY KEY, -- ast_...
    test_case_id VARCHAR(36) NOT NULL REFERENCES test_cases(id) ON DELETE CASCADE,
    evaluator_type VARCHAR(64) NOT NULL, -- exact_match, contains, regex_match, json_schema, semantic
    config JSONB NOT NULL,
    weight NUMERIC(3, 2) NOT NULL DEFAULT 1.0,
    is_blocking BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE INDEX idx_assertion_configs_case ON assertion_configs(test_case_id);
```

---

### 3.7 Table: `test_runs`
Master execution record for a test suite against a prompt version.

```sql
CREATE TABLE test_runs (
    id VARCHAR(36) PRIMARY KEY, -- run_...
    prompt_version_id VARCHAR(36) NOT NULL REFERENCES prompt_versions(id) ON DELETE RESTRICT,
    snapshot_id VARCHAR(36) NOT NULL REFERENCES suite_snapshots(id) ON DELETE RESTRICT,
    provider_name VARCHAR(64) NOT NULL,
    model_name VARCHAR(128) NOT NULL,
    sampling_params JSONB NOT NULL,
    concurrency_limit INTEGER NOT NULL DEFAULT 5,
    status VARCHAR(32) NOT NULL DEFAULT 'PENDING', -- PENDING, RUNNING, COMPLETED, FAILED, CANCELLED
    total_cases INTEGER NOT NULL DEFAULT 0,
    passed_cases INTEGER NOT NULL DEFAULT 0,
    failed_cases INTEGER NOT NULL DEFAULT 0,
    errored_cases INTEGER NOT NULL DEFAULT 0,
    pass_rate NUMERIC(5, 4) DEFAULT 0.0,
    total_prompt_tokens INTEGER DEFAULT 0,
    total_completion_tokens INTEGER DEFAULT 0,
    total_cost_usd NUMERIC(10, 6) DEFAULT 0.0,
    total_duration_ms INTEGER DEFAULT 0,
    idempotency_key VARCHAR(128) UNIQUE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    started_at TIMESTAMP WITH TIME ZONE,
    completed_at TIMESTAMP WITH TIME ZONE
);

CREATE INDEX idx_test_runs_prompt_version ON test_runs(prompt_version_id);
CREATE INDEX idx_test_runs_snapshot ON test_runs(snapshot_id);
CREATE INDEX idx_test_runs_status ON test_runs(status);
```

---

### 3.8 Table: `test_case_results`
Individual test case execution trace and raw response.

```sql
CREATE TABLE test_case_results (
    id VARCHAR(36) PRIMARY KEY, -- res_...
    test_run_id VARCHAR(36) NOT NULL REFERENCES test_runs(id) ON DELETE CASCADE,
    test_case_id VARCHAR(36) REFERENCES test_cases(id) ON DELETE SET NULL,
    case_key VARCHAR(128) NOT NULL,
    status VARCHAR(16) NOT NULL, -- PASSED, FAILED, ERROR
    rendered_messages JSONB NOT NULL,
    raw_response_text TEXT NOT NULL,
    provider_usage JSONB DEFAULT '{}'::jsonb,
    latency_ms INTEGER NOT NULL,
    failure_reason TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_test_case_results_run ON test_case_results(test_run_id);
CREATE INDEX idx_test_case_results_status ON test_case_results(status);
```

---

### 3.9 Table: `assertion_results`
Individual assertion outcomes per test case result.

```sql
CREATE TABLE assertion_results (
    id VARCHAR(36) PRIMARY KEY, -- asr_...
    test_case_result_id VARCHAR(36) NOT NULL REFERENCES test_case_results(id) ON DELETE CASCADE,
    evaluator_type VARCHAR(64) NOT NULL,
    status VARCHAR(16) NOT NULL, -- PASSED, FAILED, ERROR
    score NUMERIC(5, 4) NOT NULL,
    diagnostic_message TEXT,
    details JSONB DEFAULT '{}'::jsonb,
    evaluated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_assertion_results_case_result ON assertion_results(test_case_result_id);
```

---

### 3.10 Table: `regression_comparisons`
Comparative analysis between baseline and candidate runs.

```sql
CREATE TABLE regression_comparisons (
    id VARCHAR(36) PRIMARY KEY, -- cmp_...
    baseline_run_id VARCHAR(36) NOT NULL REFERENCES test_runs(id) ON DELETE RESTRICT,
    candidate_run_id VARCHAR(36) NOT NULL REFERENCES test_runs(id) ON DELETE RESTRICT,
    total_comparable_cases INTEGER NOT NULL,
    baseline_pass_rate NUMERIC(5, 4) NOT NULL,
    candidate_pass_rate NUMERIC(5, 4) NOT NULL,
    pass_rate_delta NUMERIC(5, 4) NOT NULL,
    newly_passing_count INTEGER NOT NULL DEFAULT 0,
    newly_failing_count INTEGER NOT NULL DEFAULT 0,
    persistent_failures_count INTEGER NOT NULL DEFAULT 0,
    mcnemar_statistic NUMERIC(8, 4),
    mcnemar_p_value NUMERIC(8, 6),
    is_statistically_significant BOOLEAN NOT NULL DEFAULT FALSE,
    evaluation_mode VARCHAR(32) NOT NULL DEFAULT 'DESCRIPTIVE_ONLY',
    drift_metrics JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_comparison_runs UNIQUE (baseline_run_id, candidate_run_id)
);

CREATE INDEX idx_comparisons_baseline ON regression_comparisons(baseline_run_id);
CREATE INDEX idx_comparisons_candidate ON regression_comparisons(candidate_run_id);
```

---

### 3.11 Tables: `quality_gate_policies` & `quality_gate_evaluations`

```sql
CREATE TABLE quality_gate_policies (
    id VARCHAR(36) PRIMARY KEY, -- pol_...
    name VARCHAR(128) NOT NULL UNIQUE,
    description TEXT,
    min_pass_rate NUMERIC(5, 4) NOT NULL DEFAULT 0.90,
    max_critical_failures INTEGER NOT NULL DEFAULT 0,
    max_regression_tolerance INTEGER NOT NULL DEFAULT 0,
    max_latency_increase_percent NUMERIC(5, 2) DEFAULT 20.0,
    required_assertion_types JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE quality_gate_evaluations (
    id VARCHAR(36) PRIMARY KEY, -- qge_...
    policy_id VARCHAR(36) NOT NULL REFERENCES quality_gate_policies(id) ON DELETE RESTRICT,
    test_run_id VARCHAR(36) REFERENCES test_runs(id) ON DELETE CASCADE,
    comparison_id VARCHAR(36) REFERENCES regression_comparisons(id) ON DELETE CASCADE,
    outcome VARCHAR(16) NOT NULL, -- PASS, FAIL, INCONCLUSIVE
    decision_rationale TEXT NOT NULL,
    rule_evaluations JSONB NOT NULL,
    evaluated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_quality_gate_eval_run ON quality_gate_evaluations(test_run_id);
CREATE INDEX idx_quality_gate_eval_cmp ON quality_gate_evaluations(comparison_id);
```

---

## 4. Immutability Enforcement & Audit Architecture

1. **Published Prompt Immutability:** An application-level and database-level trigger verifies `prompt_versions.status`. Updates to `messages_template` or `variable_definitions` on a record with `status = 'PUBLISHED'` are rejected with `PromptImmutabilityViolationError`.
2. **Snapshot Frozen Data:** `suite_snapshots` embeds the entire test suite state in `cases_data` JSONB. Subsequent additions or deletions to `test_cases` have zero impact on previously created snapshots.
3. **Execution Trace Non-Repudiation:** `test_runs`, `test_case_results`, and `assertion_results` are strictly append-only. No `UPDATE` or `DELETE` operations are supported through the public API.

