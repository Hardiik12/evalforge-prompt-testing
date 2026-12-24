# EvalForge Project 04 — Prompt Testing Framework
## Architectural Specification & System Design (Phase 0)

**Author:** Principal LLM Evaluation Architect, Prompt Engineering Systems Architect, and Test Infrastructure Engineer  
**System Name:** `evalforge-prompt-testing` (Project 04)  
**Status:** Architectural Specification & Design (Phase 0 — Design Only)  
**Ecosystem Position:** Project 04 of 05 in the EvalForge AI Evaluation Suite  
**Target Port:** `8003` (Standalone FastAPI Service)  

---

## 1. Executive Summary & Problem Context

In modern generative AI engineering, prompts function as executable software source code. However, unlike traditional software code—which benefits from compilers, static type checkers, version control, unit tests, and continuous integration pipelines—prompts are frequently managed as unversioned string literals embedded directly in application business logic.

This lack of engineering discipline creates critical failure modes in production AI systems:
1. **Silent Regressions:** Modifying a prompt to fix an edge case in one scenario frequently breaks previously functional behavior in other scenarios without warning.
2. **Stochastic Uncertainty:** Due to the non-deterministic nature of autoregressive language generation, single-shot manual testing in web playgrounds fails to provide statistical confidence.
3. **Provider & Model Drift:** Upstream model providers regularly update model checkpoints, altering prompt instruction-following behaviors, output formatting, and token economics without explicit changelogs.
4. **Lack of Automated Quality Gates:** Pull requests modifying prompt strings are merged without automated assertion suites, leading to runtime schema violations, hallucinations, and security vulnerabilities.

### System Purpose
**Project 04 (`evalforge-prompt-testing`)** delivers an independent, enterprise-grade **Prompt Testing Framework**. It enables engineers to:
- Formulate, version, and catalog prompts with typed variable contracts and immutable published snapshots.
- Formulate and snapshot repeatable test suites with diverse challenge tags and criticality tiers.
- Execute automated assertion suites combining deterministic lexical, structural, and schema evaluators with calibrated semantic and custom evaluators.
- Perform rigorous regression comparisons between prompt versions using paired statistical hypothesis testing (e.g. McNemar's test).
- Enforce automated, fail-closed quality gates in continuous integration pipelines.

---

## 2. EvalForge Ecosystem Architecture & Integration Investigation

### 2.1 Ecosystem Context
The EvalForge ecosystem comprises five specialized, decoupled evaluation systems:
- **Project 01 (`rag-evaluation-system`, Port 8000):** Information retrieval evaluation, semantic chunking, and retrieval metrics (Recall@K, MRR, nDCG@K).
- **Project 02 (`evalforge-hallucination-detector`, Port 8001):** Token-level Natural Language Inference (NLI) claim extraction and verification using cross-encoders (DeBERTa-v3).
- **Project 03 (`evalforge-llm-judge`, Port 8002):** Multidimensional rubric evaluation (Likert scoring), position/verbosity bias testbeds, and cross-project orchestration.
- **Project 04 (`evalforge-prompt-testing`, Port 8003):** Versioned prompt testing, assertion execution, regression detection, and quality gates.
- **Project 05 (`evalforge-safety-redteam`, Port 8004, Planned):** Adversarial red-teaming, safety boundary testing, and jailbreak defense.

### 2.2 Investigation of Existing Ecosystem Conventions

A forensic review of Projects 01, 02, and 03 reveals established design conventions that must be harmonized without introducing runtime coupling:

| Architectural Dimension | Existing Ecosystem Pattern (P01–P03) | Project 04 Disposition | Rationale |
| :--- | :--- | :--- | :--- |
| **Decoupled Autonomy** | Each project has its own virtualenv, dependencies, database, and test suite. | **Adopt Fully** | P04 must run 100% standalone on port 8003 with zero runtime import dependencies on P01, P02, or P03. |
| **API Versioning** | Canonical `/api/v1` prefix for all operational routes; root `/health` probe. | **Adopt Fully** | Guarantees predictable gateway routing and uniform liveness monitoring. |
| **Identifiers & Keys** | Prefixed identifiers (`run_...`, `exp_...`, `case_...`). | **Adopt Fully** | High-cardinality, grep-friendly IDs: `pmt_...` (prompt), `ver_...` (version), `ste_...` (suite), `tst_...` (test run). |
| **Fingerprints & Hashes** | SHA-256 computed on deterministic canonical JSON bytes (`sort_keys=True`). | **Adopt Fully** | All prompts, datasets, and rendered outputs must have immutable SHA-256 fingerprints to guarantee audit provenance. |
| **Execution Provenance** | Strict capture of model name, pinned revision, sampling parameters, latency, tokens, cost. | **Adopt Fully** | Distinguish provider-reported token usage from system-measured round-trip latency; record seed and temperature. |
| **Idempotency & Retries** | Differentiate `ConnectTimeout` (retryable) from `ReadTimeout` (non-retryable on POST); SHA-256 idempotency cache. | **Adopt Fully** | Prevents duplicate LLM billing and race conditions during concurrent test runner execution. |
| **Configuration** | `pydantic-settings` with `.env` loading; strictly no secrets in source code. | **Adopt Fully** | Universal configuration model ensuring safe containerization and local testing. |
| **Storage & Persistence** | PostgreSQL 15+ canonical persistence with SQLite fallback for local unit tests; SQLAlchemy 2.x + Alembic. | **Adopt Fully** | Zero-configuration local development paired with production relational integrity. |
| **Metric Separation** | Strict mathematical isolation of metric families; cross-topology comparison tagged `DESCRIPTIVE_ONLY`. | **Adopt & Adapt** | Prompt assertion pass rates are binary/proportional metrics; they must never be conflated with IR metrics or Likert scores. |

---

## 3. High-Level System Architecture

Project 04 follows a clean layered architecture with explicit dependency inversion, isolating API ingress, workflow orchestration, evaluation logic, provider adapters, and persistence.

```mermaid
flowchart TD
    Client["Client / CI Pipeline / Web UI"] --> API["FastAPI Application Layer<br>(Port 8003 /api/v1)"]

    subgraph CoreEngine ["Project 04: Prompt Testing Engine"]
        API --> Orchestrator["Test Runner Orchestrator"]
        API --> PromptService["Prompt Registry Service"]
        API --> SuiteService["Test Case & Suite Service"]
        API --> RegEngine["Regression Analysis Engine"]
        API --> GateEngine["Quality Gate Engine"]

        PromptService --> PromptRepo["Prompt Versioning & Hashing Engine"]
        SuiteService --> SnapshotRepo["Dataset Snapshot & Provenance Engine"]

        Orchestrator --> PromptRepo
        Orchestrator --> SnapshotRepo
        Orchestrator --> Concurrency["Async Concurrency Controller<br>(Semaphore-bounded)"]
        
        Concurrency --> ProviderLayer["LLM Provider Layer"]
        subgraph Providers ["Provider Adapters"]
            MockProvider["MockProviderAdapter<br>(Deterministic & Fault Injected)"]
            OpenAIProvider["OpenAIProviderAdapter<br>(GPT-4o, o1, mini)"]
            AnthropicProvider["AnthropicProviderAdapter<br>(Claude 3.5 Sonnet)"]
            GeminiProvider["GeminiProviderAdapter<br>(Gemini 1.5 Pro/Flash)"]
            LocalProvider["LocalEngineAdapter<br>(vLLM / Ollama)"]
        end
        ProviderLayer --> MockProvider
        ProviderLayer --> OpenAIProvider
        ProviderLayer --> AnthropicProvider
        ProviderLayer --> GeminiProvider
        ProviderLayer --> LocalProvider

        ProviderLayer --> RawOutput["Raw Model Responses"]
        RawOutput --> AssertionEngine["Pluggable Assertion Engine"]

        subgraph Evaluators ["Evaluator Types"]
            ExactEval["Exact / Substring Match"]
            RegexEval["Regex Pattern Match"]
            JsonEval["JSON Schema / Key Validator"]
            SemanticEval["Semantic Similarity (Vector/Cross-Encoder)"]
            CustomEval["Custom Python Sandbox Evaluator"]
        end
        AssertionEngine --> ExactEval
        AssertionEngine --> RegexEval
        AssertionEngine --> JsonEval
        AssertionEngine --> SemanticEval
        AssertionEngine --> CustomEval

        AssertionEngine --> ExecutionTrace["Execution Trace & Results Aggregator"]
    end

    subgraph StorageLayer ["Persistence Layer"]
        ExecutionTrace --> DBRepository["Relational Database Repository"]
        PromptRepo --> DBRepository
        SnapshotRepo --> DBRepository
        RegEngine --> DBRepository
        GateEngine --> DBRepository

        DBRepository --> DB[("PostgreSQL 15+ Canonical<br>(SQLite Local Dev / Testing)")]
        DBRepository --> AuditLog["Append-Only Audit Log"]
    end

    subgraph EcosystemInteroperability ["Ecosystem Ingestion & Orchestration (Future)"]
        P03["Project 03: LLM Judge<br>(Port 8002)"] -.->|HTTP Test Ingestion| API
        API -.->|Candidate Answer Feeds| P01["Project 01: RAG System<br>(Port 8000)"]
    end
```

---

## 4. Module Boundaries & Responsibilities

The system is partitioned into eight strictly defined functional modules (A through H):

### Module A: Prompt Registry
- **Responsibility:** Manages the authoring, templating, validation, and immutable publishing of prompt versions.
- **Key Concepts:**
  - `PromptFamily`: High-level logical prompt entity (e.g. `customer-support-triage`, `sql-generator`).
  - `PromptVersion`: Versioned snapshot of the prompt template (`v1.0.0`, `v1.1.0`).
  - Multi-Message Structure: Explicit separation of message roles (`system`, `developer`, `user`).
  - Variable Contract: Declarative typed variable schema (e.g. `{{ query }}: string`, `{{ context }}: string`, `{{ max_words }}: integer`).
  - Immutability: Once published, a prompt version cannot be updated or deleted. Any modification creates a new draft version.
  - Deterministic Fingerprinting: Canonical SHA-256 hash computed over message templates and variable definitions.

### Module B: Test Case Registry
- **Responsibility:** Manages test inputs, expected outcomes, challenge metadata, and immutable dataset snapshots.
- **Key Concepts:**
  - `TestSuite`: Grouping of related test cases targeting a specific capability or prompt family.
  - `TestCase`: Individual test item with input variable values, expected response characteristics, challenge tags (e.g. `edge_case`, `formatting`, `adversarial`), and criticality tier (`CRITICAL` vs `NORMAL`).
  - `SuiteSnapshot`: Frozen, immutable point-in-time snapshot of test cases with a composite SHA-256 fingerprint. Prevents test cases from mutating during active evaluation runs.
  - Validation: Fail-closed verification ensuring all required prompt variables are satisfied by test case inputs.

### Module C: Assertion Engine
- **Responsibility:** Evaluates model outputs against configured acceptance criteria.
- **Key Concepts:**
  - Evaluator Taxonomy: Strict separation between **Deterministic Evaluators** (zero stochasticity, zero API cost) and **Model-Dependent Evaluators** (semantic embeddings or LLM-assisted checks).
  - Pluggable Evaluators:
    1. `exact_match`: Strict lexical match (with configurable case sensitivity and whitespace normalization).
    2. `contains` / `does_not_contain`: Substring presence/absence verification.
    3. `regex_match`: Regular expression matching and group extraction.
    4. `json_schema`: Pydantic / Draft-07 JSON schema compliance.
    5. `keys_and_types`: Validates dictionary keys and scalar/array types without full schema overhead.
    6. `semantic_similarity`: Cosine similarity over normalized sentence embeddings ($s \in [-1.0, 1.0]$).
    7. `custom_python`: Programmatic assertion function executing in a restricted namespace.
  - Diagnostic Transparency: Every assertion failure produces a structured diagnostic explanation detailing expected vs actual values.

### Module D: LLM Provider Layer
- **Responsibility:** Abstracts model invocation behind a uniform, asynchronous interface.
- **Key Concepts:**
  - `ProviderAdapter`: Abstract base class enforcing uniform invocation contracts across all models.
  - `MockProviderAdapter`: Deterministic in-memory adapter supporting fixed responses, dynamic template echo, latency simulation, and fault injection (timeouts, rate limits, malformed JSON).
  - Commercial Adapters: OpenAI (`gpt-4o`, `gpt-4o-mini`, `o1`), Anthropic (`claude-3-5-sonnet`), and Google Gemini.
  - Local Engines: Local inference via vLLM and Ollama exposing OpenAI-compatible endpoints.
  - Telemetry Capture: Separation of provider-reported metadata (prompt tokens, completion tokens) from independently measured metrics (round-trip latency, connection duration, estimated cost).

### Module E: Test Runner
- **Responsibility:** Orchestrates parallel execution of test cases against target prompts and records full execution traces.
- **Key Concepts:**
  - Bounded Concurrency: Manages execution concurrency via `asyncio.Semaphore` to respect provider rate limits (RPM/TPM).
  - Timeout Management: Per-case request timeouts and global suite execution deadlines.
  - Retry Policy: Safe retry on `ConnectTimeout`; fail-closed abortion on `ReadTimeout` to prevent duplicate billing and ambiguous execution state.
  - Trace Persistence: Records rendered prompt string, raw provider response, assertion evaluations, latency, token consumption, and exit status.

### Module F: Regression Engine
- **Responsibility:** Performs comparative statistical evaluation between baseline and candidate prompt runs.
- **Key Concepts:**
  - Paired Case Comparison: Matches executions of baseline prompt $V_{\text{base}}$ and candidate prompt $V_{\text{cand}}$ on identical test cases.
  - Net Regression Metric: $\Delta P = P_{\text{cand}} - P_{\text{base}}$.
  - Case Transition Matrix: Categorizes cases into Newly Passing (Fixes), Newly Failing (Regressions), Persistently Passing, and Persistently Failing.
  - Statistical Hypothesis Testing: Evaluates paired binary outcomes via **McNemar's Test** ($\chi^2$ with Yates' continuity correction) or exact binomial test for small samples ($N < 25$).
  - Structural Drift Detection: Tracks output token length ratios, JSON schema compatibility shifts, and latency/cost deltas.

### Module G: Quality Gate Engine
- **Responsibility:** Evaluates test run or regression results against configurable deployment policies.
- **Key Concepts:**
  - Policy Rules:
    - Minimum Pass Rate: Overall assertion pass rate threshold (e.g. $\ge 95\%$).
    - Zero Critical Failures: Rejection if any `CRITICAL` test case fails.
    - Maximum Regression Tolerance: Zero tolerance for newly failing cases ($F_{\text{new}} \le 0$).
    - Assertion Coverage: Mandatory presence of required assertion types (e.g. schema validation).
  - Gate Outcomes: `PASS`, `FAIL`, `INCONCLUSIVE` (e.g. when execution experienced infrastructure errors exceeding fault tolerance).
  - Decision Explanation: Machine-readable audit rationale detailing exactly which rule was triggered.

### Module H: API and Ecosystem Integration
- **Responsibility:** Exposes RESTful endpoints and defines future cross-project integration contracts.
- **Key Concepts:**
  - RESTful Ingress: Standardized CRUD and execution endpoints under `/api/v1`.
  - Idempotent Triggering: Support for client-supplied `Idempotency-Key` headers.
  - Future Interoperability: Ability to export prompt execution traces as candidate answer streams for Project 01 (RAG benchmarking) or Project 03 (Judge evaluation) without tight runtime coupling.

---

## 5. Execution Lifecycle & End-to-End Sequence

The following sequence diagram illustrates the lifecycle of a prompt test execution, regression analysis, and quality gate evaluation:

```mermaid
sequenceDiagram
    autonumber
    actor Developer as Developer / CI Pipeline
    participant API as FastAPI Ingress (/api/v1)
    participant Runner as Test Runner Orchestrator
    participant PromptRepo as Prompt Registry
    participant SuiteRepo as Test Suite Registry
    participant Provider as LLM Provider Adapter
    participant Assertion as Assertion Engine
    participant DB as Persistence Layer
    participant RegEngine as Regression Engine
    participant Gate as Quality Gate Engine

    Developer->>API: POST /api/v1/test-runs (prompt_id, version, suite_id, snapshot_id)
    API->>PromptRepo: Fetch published PromptVersion (immutable)
    API->>SuiteRepo: Fetch SuiteSnapshot (immutable)
    API->>DB: Create TestRun record (Status: RUNNING)
    API-->>Developer: HTTP 202 Accepted (test_run_id, status: RUNNING)

    par Parallel Case Execution (Bounded Concurrency)
        Runner->>PromptRepo: Render prompt template with case input variables
        Runner->>Provider: Invoke model (rendered_prompt, sampling_params)
        Provider-->>Runner: Raw LLM response + token telemetry
        Runner->>Assertion: Evaluate configured assertions on response
        Assertion-->>Runner: Assertion outcomes (PASS/FAIL + diagnostics)
        Runner->>DB: Persist TestCaseResult + AssertionResult records
    end

    Runner->>DB: Update TestRun (Status: COMPLETED, pass_rate, duration, tokens, cost)

    opt If Baseline Run Specified
        Developer->>API: POST /api/v1/comparisons (baseline_run_id, candidate_run_id)
        API->>RegEngine: Execute comparative analysis
        RegEngine->>DB: Fetch paired TestCaseResults
        RegEngine->>RegEngine: Compute McNemar test, deltas, structural drift
        RegEngine->>DB: Persist RegressionComparison record
        RegEngine-->>API: Return comparison results
    end

    Developer->>API: POST /api/v1/quality-gates/evaluate (run_id / comparison_id, policy_id)
    API->>Gate: Evaluate against QualityGatePolicy
    Gate->>Gate: Check min_pass_rate, critical_failures, regression_tolerance
    Gate->>DB: Persist QualityGateEvaluation record
    Gate-->>Developer: HTTP 200 OK (Outcome: PASS | FAIL | INCONCLUSIVE, rationale)
```

---

## 6. Concurrency, Timeout & Reliability Architecture

Prompt testing requires executing dozens or hundreds of LLM calls in parallel. To prevent cascade failures, rate-limiting violations, and runaway cloud costs:

1. **Concurrency Control:** Execution is bounded per test run using an asynchronous worker pool managed by `asyncio.Semaphore(concurrency_limit)`. The default concurrency limit is 5 workers, configurable up to 20 for enterprise tiers.
2. **Timeout Boundaries:**
   - **Socket Connect Timeout:** `5.0s`. If connection fails, retry with exponential backoff up to 3 times.
   - **Request Read Timeout:** `30.0s` (per LLM call). If a read timeout occurs on an active call, **do not retry blindly**. Mark the case as `TIMEOUT_ERROR` with `ambiguous_outcome: True` to prevent duplicate billing.
   - **Global Suite Timeout:** `600.0s` (10 minutes). If exceeded, graceful cancellation terminates remaining workers and stages completed results with `status: TIMEOUT_ABORTED`.
3. **Connection Pooling:** All external HTTP adapters utilize persistent `httpx.AsyncClient` instances with connection pooling, keep-alive, and explicit resource cleanup in `finally` blocks.

---

## 7. Explicit Out-of-Scope Items for Project 04

To maintain clean architectural boundaries and prevent scope creep:
- **No Dynamic Prompt Optimization / Auto-Prompting:** P04 does not implement DSPy-style reinforcement learning prompt optimizers or genetic mutation loops. P04 evaluates prompts authored by humans or upstream services.
- **No In-Memory Vector Database Hosting:** P04 does not manage internal Milvus/Qdrant clusters. Semantic similarity assertions rely on lightweight local sentence-transformers or external embedding APIs.
- **No Synthetic Benchmark Generation:** P04 does not automatically synthesize fake gold test cases. Test suites must be explicitly curated or imported from authenticated files.
- **No Direct Model Fine-Tuning:** P04 tests prompt instructions against fixed model checkpoints; it does not trigger LoRA training or weight fine-tuning.
- **No Token-Level NLI Verification:** Detailed token-level claim hallucination detection belongs exclusively to Project 02 (`evalforge-hallucination-detector`).

