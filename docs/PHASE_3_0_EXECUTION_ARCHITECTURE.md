# EvalForge Project 04 — Phase 3.0
## LLM Execution & Runner Architecture Specification

**Repository:** `evalforge-prompt-testing`  
**Port:** `8003`  
**Role:** Senior LLM Infrastructure Architect, Backend Systems Engineer, and Test Automation Architect  
**Status:** Architecture & Design Specification (Phase 3.0 — Design Only)  
**Date:** 2026-11-10  

---

## 1. Executive Summary & Problem Context

In EvalForge Project 04, Phases 1.0 through 2.1.1 established the data governance foundation:
- **Prompt Registry:** Immutable prompt families, version lifecycles (`DRAFT` $\to$ `PUBLISHED` $\to$ `DEPRECATED`), Jinja2 templating with strict variable contracts, and deterministic cryptographic fingerprinting (`PROMPT_V1`, `PROMPT_V2`).
- **Dataset Registry:** Test case catalogs, test suite memberships with explicit ordering, secret scanning, and point-in-time immutable snapshots protected by database-level triggers and deterministic content fingerprinting (`DATASET_V1`, `DATASET_V2`).

Phase 3.0 defines the **Execution & Runner Engine** that bridges these two immutable pillars. The runner executes a frozen `SuiteSnapshot` against an immutable `PromptVersion` using pluggable, vendor-neutral LLM providers, evaluates responses against declarative assertions, and records comprehensive audit trails of every provider attempt, token count, latency measurement, and assertion result.

```mermaid
flowchart TD
    subgraph Storage["Immutable Foundations (Phases 1 & 2)"]
        PV["PromptVersion (PUBLISHED)<br/>Fingerprint: PROMPT_V2:..."]
        SS["SuiteSnapshot (FROZEN)<br/>Fingerprint: DATASET_V2:..."]
    end

    subgraph Intake["Execution Intake (Phase 3.0 Design)"]
        REQ["POST /api/v1/executions<br/>Idempotency Key & Config"]
        VAL["Verification & Identity Binding<br/>Verify Fingerprints & Contracts"]
        RUN["ExecutionRun Entity<br/>Status: QUEUED"]
    end

    subgraph Engine["Asynchronous Runner Engine"]
        SCHED["Concurrency Scheduler<br/>asyncio.Semaphore(max_concurrency)"]
        subgraph Pipeline["Case Execution Pipeline"]
            REND["1. Hydrate & Render Prompt"]
            PROV["2. Provider Invocation & Retries"]
            NORM["3. Normalize Response & Usage"]
            ASST["4. Evaluate Assertion Suite"]
            PERS["5. Persist Case & Attempt Results"]
        end
    end

    subgraph Completion["Finalization"]
        SUMM["Aggregate Metrics & Pass Rates"]
        TERM["Terminal State<br/>COMPLETED / COMPLETED_WITH_FAILURES"]
    end

    PV --> VAL
    SS --> VAL
    REQ --> VAL
    VAL --> RUN
    RUN --> SCHED
    SCHED --> REND
    REND --> PROV
    PROV --> NORM
    NORM --> ASST
    ASST --> PERS
    PERS --> SUMM
    SUMM --> TERM
```

---

## 2. Execution Lifecycle

The execution lifecycle spans eleven discrete stages. Every stage is designed for strict auditability, deterministic reproducibility, and zero data loss in the event of mid-flight worker interruption.

```mermaid
stateDiagram-v2
    [*] --> QUEUED: 1. Request Intake & Validation
    QUEUED --> RUNNING: 5. Scheduler Dispatches Tasks
    QUEUED --> CANCELLED: User Cancellation / Timeout

    state RUNNING {
        [*] --> Rendering
        Rendering --> InvokingProvider
        InvokingProvider --> Normalizing
        Normalizing --> EvaluatingAssertions
        EvaluatingAssertions --> PersistingCase
        PersistingCase --> [*]
    }

    RUNNING --> COMPLETED: All Cases Passed (0 Failures, 0 Errors)
    RUNNING --> COMPLETED_WITH_FAILURES: All Cases Finished (≥1 Failure/Error)
    RUNNING --> FAILED: Systemic / DB Infrastructure Failure
    RUNNING --> CANCELLED: Cancellation Token Triggered

    COMPLETED --> [*]
    COMPLETED_WITH_FAILURES --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

### 2.1 The Eleven Lifecycle Stages

1. **Execution Request Intake:**
   - Client sends `POST /api/v1/executions` containing target `prompt_version_id`, `snapshot_id`, `provider`, `model`, execution parameters (temperature, max_tokens, seed), assertion configurations, concurrency limits, and an optional client-supplied `idempotency_key`.
   - If an execution matching the `idempotency_key` already exists, return the existing execution immediately with `HTTP 200 OK` (deduplication).

2. **Prompt-Version Resolution & Immutability Verification:**
   - Look up the `PromptVersion` record by ID.
   - Enforce that `status == "PUBLISHED"`. Attempting to execute against a `DRAFT` or `DEPRECATED` prompt version is rejected with `PromptNotExecutableError` (`HTTP 422`).
   - Recompute and verify the `PROMPT_V2` fingerprint against the stored fingerprint. Any database-level tampering triggers a hard abort.

3. **Snapshot Resolution & Cryptographic Verification:**
   - Look up the `SuiteSnapshot` record by ID.
   - Verify that `case_count > 0` (empty snapshots cannot be executed).
   - Recompute and verify the snapshot's `DATASET_V2` content fingerprint against the stored snapshot fingerprint. If tampered, raise `SnapshotIntegrityError`.

4. **Execution Configuration Validation:**
   - Validate prompt variables against test cases: Ensure every case in the snapshot satisfies the required variable contract defined in the prompt version (`variable_definitions`).
   - Validate execution parameters: Ensure `temperature` $\in [0.0, 2.0]$, `max_tokens` $\in [1, 32768]$, `timeout_seconds` $\in [1, 300]$, `max_concurrency` $\in [1, 50]$.
   - Validate assertion definitions: Ensure assertion types are supported and their configuration parameters are well-formed JSON structures.

5. **Test-Case Scheduling & Run Record Initialization:**
   - Create and commit the parent `ExecutionRun` record with status `QUEUED`.
   - Freeze the execution identity: store the resolved `prompt_fingerprint`, `dataset_fingerprint`, model, provider, and canonical execution configuration.
   - Initialize an asynchronous execution task governed by an `asyncio.Semaphore` bounded to `max_concurrency`.

6. **Prompt Rendering:**
   - For each case, retrieve the frozen `input_variables` from the snapshot.
   - Hydrate variables into the prompt version's `messages_template` using the sandboxed Jinja2 template engine.
   - Validate that all required template placeholders were successfully rendered and no unresolved template syntax remains.

7. **Provider Invocation & Attempt Tracking:**
   - Dispatch the rendered messages payload to the registered `LLMProviderAdapter`.
   - Wrap the call in an asynchronous timeout (`per_request_timeout_seconds`).
   - Record every HTTP attempt in a `ProviderAttempt` audit entity, capturing attempt index, start time, completion time, latency, HTTP status, and raw response headers.
   - If a retryable error occurs (e.g., HTTP 429 Rate Limit, HTTP 503 Service Unavailable), compute exponential backoff with full jitter and retry up to `max_retries`.

8. **Response Normalization:**
   - Normalize the raw provider response into a uniform internal contract: `text_content`, `finish_reason` (`stop`, `length`, `content_filter`, `error`), latency in milliseconds, and token usage (`input_tokens`, `output_tokens`, `total_tokens`).
   - Compute SHA-256 hash of the normalized completion text for deduplication and audit tracking.

9. **Assertion Evaluation:**
   - Pass the normalized text response, case `expected_outcomes`, and execution context into the `AssertionEngine`.
   - Execute all configured assertions (e.g., `exact_match`, `regex`, `json_schema`, `numeric_tolerance`).
   - For each assertion, produce an `AssertionResult` capturing `status` (`PASSED`, `FAILED`, `ERROR`, `SKIPPED`), actual observed value, expected reference value, continuous score $[0.0, 1.0]$, and diagnostic message.

10. **Result Persistence & Transaction Boundary:**
    - In an isolated database transaction, persist:
      - The `ExecutionCaseResult` record.
      - All associated `ProviderAttempt` records (including failed and retried attempts).
      - All associated `AssertionResult` records.
    - Transaction commits per case: Partial progress is durably saved immediately upon case completion, preventing loss of expensive LLM completions if the run is subsequently interrupted or cancelled.

11. **Execution Completion & Summary Generation:**
    - Once all scheduled cases reach a terminal case status (`PASSED`, `FAILED`, `ERROR`), update the parent `ExecutionRun`.
    - Compute aggregates: total elapsed wall-clock time, cumulative latency sum, total input tokens, total output tokens, estimated financial cost in USD, pass count, fail count, and error count.
    - Transition `ExecutionRun.status` to `COMPLETED` (if 100% of cases passed) or `COMPLETED_WITH_FAILURES` (if $\ge 1$ case failed assertions or encountered unrecoverable provider errors).
    - Set `completed_at_utc = CURRENT_TIMESTAMP`.

---

## 3. State Machine & Transition Invariants

### 3.1 Execution Run State Machine

```
               ┌───────────┐
               │  QUEUED   │
               └─────┬─────┘
                     │ (Worker picks up job)
                     ▼
               ┌───────────┐
       ┌───────┤  RUNNING  ├────────┐
       │       └─────┬─────┘        │
       │             │              │
(Abort/Failure)      │ (All cases   │ (User Cancel /
       │             │  finished)   │  Timeout)
       ▼             ▼              ▼
 ┌──────────┐  ┌───────────┐  ┌───────────┐
 │  FAILED  │  │ COMPLETED │  │ CANCELLED │
 └──────────┘  │    OR     │  └───────────┘
               │ COMPLETED_│
               │   WITH_   │
               │ FAILURES  │
               └───────────┘
```

### 3.2 State Transition Matrix

| Current State | Target State | Trigger / Condition | Preconditions | Side Effects |
| :--- | :--- | :--- | :--- | :--- |
| **NONE** | `QUEUED` | `POST /api/v1/executions` intake | Prompt is `PUBLISHED`; Snapshot is verified; variables compatible. | `ExecutionRun` persisted; `idempotency_key` indexed; task scheduled. |
| `QUEUED` | `RUNNING` | Worker initiates scheduling | Concurrency slot acquired. | `started_at_utc` set; audit event emitted. |
| `QUEUED` | `CANCELLED` | `POST /executions/{id}/cancel` | Execution has not yet started executing cases. | `completed_at_utc` set; audit event emitted. |
| `RUNNING` | `COMPLETED` | All cases finished | Every member case status is `PASSED` (`failed_count == 0`, `error_count == 0`). | Final metrics computed; `completed_at_utc` set. |
| `RUNNING` | `COMPLETED_WITH_FAILURES` | All cases finished | All cases executed, but `failed_count > 0` or `error_count > 0`. | Final metrics computed; `completed_at_utc` set. |
| `RUNNING` | `FAILED` | Systemic infrastructure error | Database connection lost, unhandled runtime exception in orchestrator. | `error_message` populated; `completed_at_utc` set. |
| `RUNNING` | `CANCELLED` | `POST /executions/{id}/cancel` OR Global Timeout | User requested cancellation or run exceeded `max_execution_timeout`. | Active tasks aborted; in-flight requests stopped; unstarted cases marked `CANCELLED`. |

### 3.3 Terminal State Invariants
- Once an `ExecutionRun` reaches `COMPLETED`, `COMPLETED_WITH_FAILURES`, `FAILED`, or `CANCELLED`, its state is **permanently immutable**.
- No subsequent request or background task can modify the execution status, case results, provider attempts, or assertion outcomes.
- Retrying an execution does **NOT** overwrite the historical execution record; it creates a brand-new `ExecutionRun` with a distinct UUID and references the prior execution as `parent_execution_id` (lineage tracking).

---

## 4. Immutable Execution Identity & Provenance

To guarantee 100% scientific reproducibility, an execution must never depend on dynamic pointers, mutable names, or ambient environment configurations.

### 4.1 Cryptographic Identity Tuple

Every `ExecutionRun` records an immutable identity tuple:

$$\text{ExecutionIdentity} = \langle \text{PromptVersionID}, \mathcal{F}_{\text{prompt}}, \text{SnapshotID}, \mathcal{F}_{\text{dataset}}, \text{Provider}, \text{Model}, \mathcal{C}_{\text{exec}}, \mathcal{C}_{\text{asst}} \rangle$$

Where:
- $\mathcal{F}_{\text{prompt}}$: Canonical `PROMPT_V2` SHA-256 fingerprint of the prompt version.
- $\mathcal{F}_{\text{dataset}}$: Canonical `DATASET_V2` SHA-256 fingerprint of the frozen test suite snapshot.
- $\text{Provider}$: Canonical provider identifier (e.g. `mock`, `openai`, `anthropic`, `gemini`).
- $\text{Model}$: Canonical model identifier string (e.g. `gpt-4o-mini-2024-07-18`, `claude-3-5-sonnet-20241022`).
- $\mathcal{C}_{\text{exec}}$: Canonical JSON representation of execution parameters:
  ```json
  {
    "temperature": 0.0,
    "top_p": 1.0,
    "max_tokens": 1024,
    "seed": 42,
    "stop_sequences": []
  }
  ```
- $\mathcal{C}_{\text{asst}}$: Canonical JSON representation of assertion specifications.

### 4.2 Composite Execution Fingerprint

The system computes a deterministic execution fingerprint:

$$\text{EXECUTION\_V1} = \text{SHA256}(\text{CanonicalJSON}(\text{ExecutionIdentity}))$$

This composite fingerprint allows regression engines and CI/CD quality gates to determine whether two test runs are identical in configuration, prompt code, and test data, allowing for strict comparative benchmarks.

### 4.3 Strict Anti-Patterns & Prohibitions
> [!CAUTION]
> 1. **No "Latest" Pointers:** Executions must never resolve a dynamic pointer such as `latest` or `active`. The request must specify the exact, immutable `prompt_version_id`.
> 2. **No Mutable Suite Execution:** Executions must never run against a mutable `TestSuite`. Executions can **only** be launched against a frozen `SuiteSnapshot`.
> 3. **No Unpinned Model Endpoints:** If a provider supports pinned dated checkpoints (e.g., `gpt-4o-2024-08-06` vs `gpt-4o`), users should be warned when using rolling aliases because provider model updates alter outputs outside EvalForge control.

---

## 5. Concurrency & Task Scheduling Architecture

### 5.1 In-Process Asynchronous Concurrency

For Phase 3, task scheduling is built on Python's asynchronous I/O (`asyncio`) primitives:
- **Concurrency Limiter:** An `asyncio.Semaphore(max_concurrency)` bounds the number of simultaneous active provider requests, protecting API keys from provider rate limits and local sockets from exhaustion.
- **Ordered Scheduling:** Snapshot cases are scheduled in strict `order_index` sequence. While cases may complete out of order due to differing model latency, their results are indexed by their canonical `order_index`.
- **Cancellation Propagation:** Each execution run possesses an `asyncio.CancellationToken` (implemented via `asyncio.Event`). Workers cooperatively check the cancellation token before initiating rendering or provider requests. When triggered, active HTTP connections are cancelled via HTTPX connection aborts.

```mermaid
flowchart LR
    Queue["Snapshot Case Queue<br/>[Case 0, Case 1, ... Case N]"] --> Sem{"asyncio.Semaphore<br/>(limit = N)"}
    Sem --> W1["Worker Task 1"]
    Sem --> W2["Worker Task 2"]
    Sem --> W3["Worker Task 3"]
    W1 --> Provider["Provider API Adapter"]
    W2 --> Provider
    W3 --> Provider
    Provider --> DB[("PostgreSQL / SQLite<br/>Case Transaction Commit")]
```

---

## 6. Project Independence & Non-Coupling Rules

Project 04 (`evalforge-prompt-testing`) must remain completely self-contained:
1. **Zero External Runtime Imports:** Project 04 must never import modules from:
   - `rag-evaluation-system` (Project 01)
   - `evalforge-hallucination-detector` (Project 02)
   - `evalforge-llm-judge` (Project 03)
2. **Autonomous Tooling:** Project 04 manages its own virtual environment, database schema, migrations, API routes, and test suite.
3. **Integration Boundaries:** Any future cross-project interactions (e.g. asking Project 03's LLM Judge to evaluate a Project 04 execution run) will occur strictly over versioned HTTP REST APIs or standardized JSON export payloads, never via shared memory or direct database linkage.

---

## 7. Phased Implementation Roadmap (Phases 3.1–3.5)

To guarantee incremental quality and empirical verification, Phase 3 execution implementation is partitioned into five sequential sub-phases:

| Phase | Milestone Name | Objective & Scope | Acceptance Gate |
| :--- | :--- | :--- | :--- |
| **Phase 3.1** | **Execution Data Model & Persistence Engine** | Implement SQLAlchemy models (`ExecutionRun`, `ExecutionCaseResult`, `ProviderAttempt`, `AssertionResult`), Alembic migration `004_execution`, and repository services. | 100% test coverage of state transitions, CASCADE protections, and live PostgreSQL trigger validations. |
| **Phase 3.2** | **Provider Abstraction & Mock Provider Engine** | Implement `LLMProviderAdapter` interface, structured error hierarchy, retry policies with backoff, token usage tracking, and the deterministic `MockProviderAdapter`. | Full simulation of successes, timeouts, rate limits (429), and ambiguous network disconnects with zero live API calls. |
| **Phase 3.3** | **Deterministic Assertion Engine** | Implement pluggable `AssertionEngine` supporting `exact_match`, `contains`, `not_contains`, `regex`, `json_validity`, `json_schema`, `required_keys`, and `numeric_tolerance`. | 100% deterministic assertion accuracy without user Python code execution (`eval`/`exec`). |
| **Phase 3.4** | **Execution Runner & Concurrency Orchestrator** | Implement `ExecutionRunnerService`, `asyncio.Semaphore` concurrency limiting, Jinja2 rendering pipeline, per-case transactional persistence, and cancellation handlers. | End-to-end execution of frozen suite snapshots against published prompt versions using mock provider on SQLite & PostgreSQL. |
| **Phase 3.5** | **Execution API Endpoints & Real Provider Adapters** | Implement FastAPI routes (`POST /executions`, `GET /executions/{id}`, `/summary`, `/cancel`), Pydantic schemas, and external provider adapters (OpenAI, Anthropic, Gemini). | Full API integration tests, RFC 7807 error conformance, zero secret leakage in logs, and complete audit closure report. |

