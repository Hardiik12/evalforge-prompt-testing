# EvalForge Project 04 — Prompt Testing Framework
## System Requirements Specification (Phase 0)

**Author:** Principal LLM Evaluation Architect & Test Infrastructure Engineer  
**System Name:** `evalforge-prompt-testing` (Project 04)  
**Status:** Canonical Requirements Specification (Phase 0 — Design Only)  
**Scope:** Functional Requirements (FR), Non-Functional Requirements (NFR), and Traceability  

---

## 1. Functional Requirements

### 1.1 Module A: Prompt Registry (FR-01)
- **FR-01.1 (Prompt Family Creation):** The system must allow users to create and manage `PromptFamily` entities with unique URL-safe slugs, names, descriptions, and metadata.
- **FR-01.2 (Multi-Role Message Templating):** Prompts must support multi-message chat architectures with explicit role definitions: `system`, `developer`, `user`, and `assistant`.
- **FR-01.3 (Variable Contract Definition):** Each prompt version must define a strict schema of expected input variables, specifying variable name, data type (`string`, `number`, `boolean`, `json`), description, default value (if optional), and whether the variable is strictly required.
- **FR-01.4 (Template Interpolation Engine):** Prompts must support standard Python f-string or double-curly-brace Jinja2-style syntax (e.g. `{{ query }}`, `{{ context }}`). The interpolation engine must fail-closed if required variables are missing or of an invalid type.
- **FR-01.5 (Immutable Version Publishing):** Prompt versions must support a draft lifecycle. A draft version can be tested and modified. Once `PUBLISHED`, the version is marked permanently immutable. No updates or deletions to template text or variable contracts are permitted.
- **FR-01.6 (Deterministic Fingerprinting):** The system must compute a deterministic SHA-256 fingerprint over the canonical JSON representation of the published message templates, variable definitions, and role order.
- **FR-01.7 (Change History & Deprecation):** Every prompt version must record author identity, creation timestamp, published timestamp, parent version reference, and a human-readable change summary. Versions may be marked `DEPRECATED` without breaking historical test execution records.

### 1.2 Module B: Test Case & Dataset Registry (FR-02)
- **FR-02.1 (Test Case Formulation):** Users must be able to define individual `TestCase` items within a `TestSuite`. Each case must contain:
  - Unique case key (e.g. `case_001_greeting`).
  - Input variable mapping (`{ "query": "Hello", "context": "..." }`).
  - Target output / gold reference response (optional).
  - Categorization tags (e.g. `["edge_case", "sql_injection", "multilingual"]`).
  - Criticality tier: `CRITICAL` (must never fail) vs `NORMAL`.
  - Active status flag.
- **FR-02.2 (Missing Variable Validation):** Before executing a test suite against a prompt version, the system must validate that the test cases supply all required variables defined by the prompt's variable contract.
- **FR-02.3 (Dataset Snapshot Immutability):** The system must support creating frozen `SuiteSnapshot` records. A snapshot captures the exact state of all active test cases at a given point in time. Test cases cannot be added, edited, or deleted from an active snapshot.
- **FR-02.4 (Composite Dataset Fingerprint):** Each snapshot must generate an immutable composite SHA-256 fingerprint computed across all constituent test cases in deterministic key order.

### 1.3 Module C: Assertion Engine (FR-03)
- **FR-03.1 (Pluggable Evaluator Interface):** The system must provide a unified abstract evaluator interface:
  ```python
  class AssertionEvaluator(ABC):
      @abstractmethod
      def evaluate(self, response_text: str, context: EvaluationContext) -> AssertionResult:
          pass
  ```
- **FR-03.2 (Deterministic Evaluator Suite):** The system must provide out-of-the-box support for:
  - `exact_match`: Strict string equivalence with flags for `case_sensitive` (bool) and `strip_whitespace` (bool).
  - `contains` / `does_not_contain`: Case-sensitive or insensitive substring inclusion/exclusion.
  - `regex_match`: Full pattern matching or search with capturing group extraction.
  - `json_schema`: Validates that the response parses as valid JSON conforming to an embedded Draft-07 JSON Schema.
  - `keys_and_types`: Validates the presence of required JSON keys and their expected primitive or composite types.
- **FR-03.3 (Model-Dependent Evaluators):** The system must support:
  - `semantic_similarity`: Cosine similarity over normalized vector embeddings against a gold reference answer ($s \ge \text{threshold}$).
  - Classification: The system must explicitly label all semantic and LLM-assisted evaluators as `MODEL_DEPENDENT` and log the embedding model name and revision.
- **FR-03.4 (Custom Python Evaluator):** The system must provide a secure programmatic interface allowing developers to write custom Python assertion functions with restricted standard-library imports and execution timeouts ($\le 1.0\text{s}$).
- **FR-03.5 (Structured Diagnostic Explanations):** Every assertion evaluation must produce an `AssertionResult` containing:
  - Outcome: `PASSED`, `FAILED`, or `ERROR`.
  - Numerical score ($1.0$ for pass, $0.0$ for fail, or continuous $[0.0, 1.0]$ for similarity).
  - Detailed diagnostic message explaining the exact discrepancy (e.g. *"Missing required key 'user_id'"*, *"Regex pattern '\d{4}-\d{2}-\d{2}' not matched"*).

### 1.4 Module D: LLM Provider Layer (FR-04)
- **FR-04.1 (Provider-Neutral Interface):** All model invocations must occur through an abstract `ProviderAdapter` interface:
  ```python
  class ProviderAdapter(ABC):
      @abstractmethod
      async def generate(self, messages: list[ChatMessage], config: SamplingConfig) -> ProviderResponse:
          pass
  ```
- **FR-04.2 (Deterministic Mock Provider):** The system must include a `MockProviderAdapter` capable of:
  - Returning pre-configured deterministic responses mapped to case keys or prompt substrings.
  - Simulating variable network latency ($0\text{ms}$ to $2000\text{ms}$).
  - Injecting controlled faults: HTTP 429 Rate Limit, HTTP 500 Internal Error, socket connect timeout, socket read timeout, malformed JSON text.
  - Operating completely offline with zero API keys or external network dependencies.
- **FR-04.3 (OpenAI Adapter):** The system must implement an `OpenAIProviderAdapter` supporting chat models (`gpt-4o`, `gpt-4o-mini`, `o1-mini`) using the official `openai` Python SDK or asynchronous HTTPX client.
- **FR-04.4 (External Secrets Management):** API keys must be loaded exclusively via environment variables (`OPENAI_API_KEY`, etc.) or secret stores. Secrets must never be stored in the database, serialized in JSON logs, or displayed in UI responses.
- **FR-04.5 (Sampling Parameter Configuration):** Every test run must record sampling parameters: `temperature`, `top_p`, `max_tokens`, `seed`, and `presence_penalty`.
- **FR-04.6 (Telemetry Separation):** The system must distinguish:
  - Provider-reported usage: `prompt_tokens`, `completion_tokens`, `total_tokens`.
  - System-measured telemetry: `round_trip_latency_ms`, `http_status_code`, `estimated_cost_usd`.

### 1.5 Module E: Test Runner & Concurrency Engine (FR-05)
- **FR-05.1 (Test Run Orchestration):** The test runner must execute a specified `TestSuite` (or `SuiteSnapshot`) against a specified `PromptVersion` using designated provider and sampling parameters.
- **FR-05.2 (Prompt Snapshot Preservation):** For every test case execution, the runner must capture and persist the exact rendered prompt messages sent to the model.
- **FR-05.3 (Raw Response Preservation):** The runner must persist the raw text returned by the model, preserving exact whitespace, newlines, and non-ASCII characters without truncation.
- **FR-05.4 (Bounded Concurrency):** Parallel case execution must be throttled using an asynchronous semaphore with a configurable concurrency limit (default: 5, range: 1–25).
- **FR-05.5 (Retry Policy for Ambiguous Failures):**
  - Socket connect timeouts are safe to retry up to 3 times with exponential backoff.
  - Read timeouts on active generation requests **must never be retried automatically** to prevent duplicate billing. Such cases must be marked as `TIMEOUT_ERROR` with `ambiguous_outcome = True`.
- **FR-05.6 (Graceful Cancellation):** The system must support canceling an in-progress test run via API (`POST /api/v1/test-runs/{run_id}/cancel`). In-flight requests must be aborted gracefully and partial results persisted with status `CANCELLED`.

### 1.6 Module F: Regression Engine (FR-06)
- **FR-06.1 (Paired Run Comparison):** The regression engine must compare a baseline test run ($R_{\text{base}}$) against a candidate test run ($R_{\text{cand}}$) executed on the same `SuiteSnapshot`.
- **FR-06.2 (Case State Transitions):** The engine must categorize every paired case into one of four transition states:
  - `PERSISTENT_PASS`: Passed in both baseline and candidate.
  - `PERSISTENT_FAIL`: Failed in both baseline and candidate.
  - `NEW_PASS` (Improvement / Fix): Failed in baseline, Passed in candidate.
  - `NEW_FAIL` (Regression): Passed in baseline, Failed in candidate.
- **FR-06.3 (Statistical Hypothesis Testing):** The engine must compute **McNemar's Test** for paired binary outcomes:
  $$\chi^2 = \frac{(|b - c| - 1)^2}{b + c}$$
  where $b$ is the count of new failures and $c$ is the count of new passes. When $b + c < 25$, the engine must automatically fall back to an exact Binomial distribution calculation.
- **FR-06.4 (Scientific Truthfulness):** If the sample size is too small ($N < 20$) or the $p$-value exceeds $\alpha = 0.05$, the system must explicitly mark the comparison as `DESCRIPTIVE_ONLY` and prohibit claims of "statistically significant improvement".
- **FR-06.5 (Structural Drift Detection):** The engine must compute:
  - Token length drift ratio: $\text{ratio} = \frac{\bar{L}_{\text{cand}}}{\bar{L}_{\text{base}}}$.
  - Latency shift: $\Delta \text{latency} = \text{mean}(\text{latency}_{\text{cand}}) - \text{mean}(\text{latency}_{\text{base}})$.
  - JSON schema conformance shifts.

### 1.7 Module G: Quality Gate Engine (FR-07)
- **FR-07.1 (Policy Definition):** Users must be able to define `QualityGatePolicy` rules specifying:
  - Minimum overall pass rate (e.g. $P \ge 90\%$).
  - Maximum critical case failures (e.g. $F_{\text{critical}} = 0$).
  - Maximum allowed new regressions (e.g. $F_{\text{new}} \le 0$).
  - Maximum allowable latency increase (e.g. $\Delta \text{latency} \le 20\%$).
  - Mandatory assertion evaluators (e.g. `json_schema` must be present).
- **FR-07.2 (Gate Evaluation):** Evaluating a test run or regression report against a policy must produce one of three discrete outcomes:
  - `PASS`: All policy conditions satisfied.
  - `FAIL`: One or more threshold rules breached.
  - `INCONCLUSIVE`: Test run aborted, cancelled, or provider infrastructure errors exceeded 10% of cases.
- **FR-07.3 (Transparent Explanation):** The gate evaluation response must return an array of rule evaluations, stating rule name, threshold, measured value, and individual pass/fail status.

### 1.8 Module H: API and Integration (FR-08)
- **FR-08.1 (RESTful Architecture):** The service must expose canonical REST endpoints under `/api/v1` matching OpenAPI 3.1 standards.
- **FR-08.2 (Idempotent Test Ingress):** `POST /api/v1/test-runs` must accept an optional `Idempotency-Key` header to prevent duplicate execution triggers.
- **FR-08.3 (Decoupled Ecosystem Contracts):** The API must support exporting execution traces to downstream services (e.g. Project 03 for LLM-as-a-Judge scoring) without importing Project 03 code.

---

## 2. Non-Functional Requirements (NFR)

- **NFR-01 (Backend Framework):** Built with Python 3.11+ using FastAPI and Pydantic v2 for type validation and high-throughput asynchronous execution.
- **NFR-02 (Database & Persistence):** PostgreSQL 15+ as canonical production database with JSONB support; SQLite for local development and headless unit tests.
- **NFR-03 (ORM & Migration Discipline):** SQLAlchemy 2.0 (asyncio-compatible) with Alembic for automated, versioned database schema migrations.
- **NFR-04 (Testing & Quality Gates):** Minimum 90% unit and integration test coverage across all core modules using `pytest`, `pytest-asyncio`, and `httpx`.
- **NFR-05 (Static Analysis & Formatting):** Zero-tolerance linting and code formatting enforced via `Ruff` (line length: 100, rules: E, F, I, UP).
- **NFR-06 (Deployment & Containerization):** Independent container packaging with `Dockerfile` and `docker-compose.yml` defining the application and PostgreSQL service. Zero Kubernetes requirement.
- **NFR-07 (Frontend Architecture):** Clean separation for a future Phase 6 web dashboard built on React 18+, Vite, TypeScript, and Tailwind CSS.
- **NFR-08 (Resource Efficiency & Zero Leaks):** Deterministic cleanup of all HTTP connections, database sessions, and background tasks.

---

## 3. Requirements Traceability Matrix

| Requirement ID | Module | Target Component | Architectural Safeguard |
| :--- | :--- | :--- | :--- |
| **FR-01.1–01.7** | Module A | `PromptService`, `PromptModel` | SHA-256 fingerprinting, published immutability gate |
| **FR-02.1–02.4** | Module B | `TestSuiteService`, `SnapshotModel` | Frozen snapshot composite hashing, variable validation |
| **FR-03.1–03.5** | Module C | `AssertionEngine`, `EvaluatorRegistry` | Deterministic vs model-dependent classification, diagnostic strings |
| **FR-04.1–04.6** | Module D | `ProviderAdapter`, `MockProvider` | Externalized secrets, telemetry vs cost separation |
| **FR-05.1–05.6** | Module E | `TestRunner`, `ConcurrencyController` | Async semaphore, non-retryable POST read timeouts |
| **FR-06.1–06.5** | Module F | `RegressionEngine`, `StatisticsService` | McNemar's test, paired binary contingency matrix |
| **FR-07.1–07.3** | Module G | `QualityGateService`, `PolicyEvaluator` | Fail-closed decision tree, multi-rule audit explanation |
| **FR-08.1–08.3** | Module H | `APIRouters`, `OpenAPISchema` | Idempotency hashing, OpenAPI 3.1 compliance |

