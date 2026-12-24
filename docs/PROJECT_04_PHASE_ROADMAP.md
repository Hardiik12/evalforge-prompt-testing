# EvalForge Project 04 — Prompt Testing Framework
## Implementation Roadmap & Milestone Acceptance Gates (Phase 0)

**Author:** Principal LLM Evaluation Architect & Engineering Lead  
**System Name:** `evalforge-prompt-testing` (Project 04)  
**Status:** Canonical Implementation Roadmap (Phase 0 — Design Only)  
**Lifecycle:** Phases 0 through 7  

---

## 1. Roadmap Overview & Phase Breakdown

```mermaid
flowchart LR
    P0["Phase 0<br>Architecture & Design"] --> P1["Phase 1<br>Core Models & Prompt Registry"]
    P1 --> P2["Phase 2<br>Test Case Registry & Snapshots"]
    P2 --> P3["Phase 3<br>Pluggable Assertion Engine"]
    P3 --> P4["Phase 4<br>Provider Layer & Test Runner"]
    P4 --> P5["Phase 5<br>Regression Engine & Quality Gates"]
    P5 --> P6["Phase 6<br>React / Vite Dashboard"]
    P6 --> P7["Phase 7<br>Ecosystem Integration"]
```

---

## 2. Phase-by-Phase Execution Plan

### Phase 0: Architecture, Requirements & Design Audit (Current Phase)
- **Objective:** Establish canonical architecture, data contracts, REST API specifications, regression methodology, and risk mitigations without writing application code.
- **Deliverables:**
  - `docs/PROJECT_04_ARCHITECTURE.md`
  - `docs/PROJECT_04_REQUIREMENTS.md`
  - `docs/PROJECT_04_API_CONTRACT.md`
  - `docs/PROJECT_04_DATA_MODEL.md`
  - `docs/PROJECT_04_EVALUATION_METHODOLOGY.md`
  - `docs/PROJECT_04_PHASE_ROADMAP.md`
  - `docs/PROJECT_04_RISK_REGISTER.md`
- **Entry Criteria:** Ecosystem investigation of Projects 01, 02, and 03.
- **Exit Criteria:** All 7 design documents approved; zero code implemented; clear acceptance criteria for Phase 1.
- **Acceptance Gate:** Complete architectural sign-off against the Phase 0 audit checklist.

---

### Phase 1: Core Domain Models, Persistence Layer & Prompt Registry
- **Objective:** Scaffold the `evalforge-prompt-testing` repository, configure SQLAlchemy 2.0 and Alembic, and implement the complete Prompt Registry service.
- **Deliverables:**
  - Repository structure, `pyproject.toml`, Ruff linting configuration.
  - SQLAlchemy models for `prompt_families` and `prompt_versions`.
  - Alembic migration environment and baseline migration script.
  - Pydantic v2 schemas for prompt creation, variable validation, and version publishing.
  - `PromptService` implementing multi-role template interpolation and SHA-256 fingerprinting.
  - REST endpoints for `POST /api/v1/prompts`, `POST /api/v1/prompts/{id}/versions`, `POST /api/v1/prompts/{id}/versions/{v}/publish`, `POST /api/v1/prompts/{id}/versions/{v}/render`.
  - Unit and integration tests for prompt registry and template interpolation.
- **Entry Criteria:** Phase 0 design documents approved.
- **Exit Criteria:** 100% test pass rate on prompt registry; published prompt immutability verified; Ruff passing with zero errors.
- **Acceptance Gate:** `pytest tests/test_prompt_registry.py` passes with $\ge 90\%$ branch coverage.

---

### Phase 2: Test Case Registry, Dataset Snapshotting & Immutability
- **Objective:** Implement test suites, individual test cases with typed input variables, and frozen dataset snapshotting.
- **Deliverables:**
  - Database models for `test_suites`, `test_cases`, and `suite_snapshots`.
  - Alembic migrations for test suite persistence.
  - `TestSuiteService` supporting CRUD operations, variable compatibility validation, and frozen snapshot compilation.
  - Composite SHA-256 fingerprinting over test case sets.
  - REST endpoints for test suites, cases, and snapshots.
  - Integration tests verifying that modifications to test cases do not mutate previously frozen snapshots.
- **Entry Criteria:** Phase 1 complete and verified.
- **Exit Criteria:** Dataset snapshots verified immutable; missing-variable validation fail-closed.
- **Acceptance Gate:** `pytest tests/test_suite_registry.py` passes.

---

### Phase 3: Pluggable Assertion Engine
- **Objective:** Implement all seven assertion evaluators with diagnostic reporting and strict deterministic/model-dependent classification.
- **Deliverables:**
  - `AssertionEvaluator` abstract interface and `EvaluatorRegistry`.
  - Deterministic evaluators: `exact_match`, `contains`, `does_not_contain`, `regex_match`, `json_schema`, `keys_and_types`.
  - Model-dependent evaluator: `semantic_similarity` with normalized sentence embeddings.
  - Secure sandboxed `custom_python` evaluator with $1.0\text{s}$ execution timeout.
  - Pydantic models for assertion configurations and results.
  - Comprehensive unit test suite exercising edge cases (malformed JSON, regex timeouts, case sensitivity).
- **Entry Criteria:** Phase 2 complete.
- **Exit Criteria:** All 7 evaluators verified; diagnostic explanations verified on failed assertions.
- **Acceptance Gate:** `pytest tests/test_assertions.py` passes with 100% assertion type coverage.

---

### Phase 4: Provider Adapter Layer & Test Runner Engine
- **Objective:** Implement the provider adapter abstraction, deterministic mock adapter, OpenAI adapter, and bounded-concurrency test runner.
- **Deliverables:**
  - `ProviderAdapter` abstract interface.
  - `MockProviderAdapter` supporting deterministic responses, latency simulation, and fault injection.
  - `OpenAIProviderAdapter` with retry management (ConnectTimeout safe retry; ReadTimeout fail-closed).
  - `TestRunner` orchestrator managing `asyncio.Semaphore` bounded concurrency.
  - Database models and repositories for `test_runs`, `test_case_results`, and `assertion_results`.
  - REST endpoints: `POST /api/v1/test-runs`, `GET /api/v1/test-runs/{id}`, `GET /api/v1/test-runs/{id}/cases`, `POST /api/v1/test-runs/{id}/cancel`.
  - Comprehensive integration tests using `MockProviderAdapter`.
- **Entry Criteria:** Phase 3 complete.
- **Exit Criteria:** End-to-end execution of a test run via API; cancellation verified; zero duplicate billing on simulated read timeouts.
- **Acceptance Gate:** `pytest tests/test_runner.py` passes.

---

### Phase 5: Regression Engine & Quality Gate Service
- **Objective:** Implement paired run comparisons, McNemar's test, output structure drift detection, and automated quality gates.
- **Deliverables:**
  - `RegressionEngine` computing paired transition matrices ($a, b, c, d$), pass rate deltas, and McNemar $\chi^2$ / exact binomial $p$-values.
  - Small sample protection enforcing `DESCRIPTIVE_ONLY` mode when $N < 20$.
  - Token length ratio and JSON schema drift detection.
  - `QualityGateEngine` evaluating test runs and comparisons against `QualityGatePolicy`.
  - REST endpoints: `POST /api/v1/comparisons`, `GET /api/v1/comparisons/{id}`, `POST /api/v1/quality-gates/policies`, `POST /api/v1/quality-gates/evaluate`.
  - Database models for comparisons and gate evaluations.
- **Entry Criteria:** Phase 4 complete.
- **Exit Criteria:** McNemar statistics verified against independent scipy calculations; quality gate outcomes (`PASS`, `FAIL`, `INCONCLUSIVE`) verified.
- **Acceptance Gate:** `pytest tests/test_regression_and_gates.py` passes.

---

### Phase 6: React / Vite Dashboard Implementation
- **Objective:** Build a responsive, modern web UI for prompt testing, test run monitoring, visual diff comparison, and gate inspection.
- **Deliverables:**
  - Frontend scaffold: React 18+, Vite, TypeScript, Tailwind CSS, Lucide icons.
  - Prompt Editor with variable highlighting and version history view.
  - Test Suite & Case Manager with assertion builder.
  - Run Execution Monitor with live status polling and progress indicators.
  - Visual Regression Diff Viewer (side-by-side prompt diffs and newly failing case highlights).
  - Quality Gate Policy configurator and release badge generator.
  - Vitest component test suite.
- **Entry Criteria:** Phase 5 complete and verified against FastAPI backend.
- **Exit Criteria:** End-to-end user workflow operational in browser; zero console errors; production Vite build succeeds.
- **Acceptance Gate:** `npm run test` and `npm run build` pass.

---

### Phase 7: Ecosystem Integration & Orchestration
- **Objective:** Establish versioned, decoupled integration with Projects 01, 02, and 03.
- **Deliverables:**
  - Export adapter allowing Project 04 prompt completion streams to be evaluated by Project 03 (LLM-as-a-Judge).
  - Candidate answer ingestion from Project 01 (RAG candidate generation).
  - Ecosystem run orchestration script and Docker Compose multi-service deployment.
  - Complete ecosystem integration test suite.
- **Entry Criteria:** Phase 6 complete.
- **Exit Criteria:** Multi-project workflows verified over loopback HTTP with zero runtime import coupling.
- **Acceptance Gate:** `pytest tests/test_ecosystem_integration.py` passes.

