# Architecture — P04 EvalForge Prompt Testing Framework

## 1. System Overview

`evalforge-prompt-testing` (port `8003`) is a full-stack prompt regression and deterministic assertion testing service consisting of an async FastAPI/SQLAlchemy backend (`56` routes under `/api/v1`) and a React/Vite/TypeScript dashboard (`frontend/`).

```mermaid
flowchart TB
    UI["React/Vite Dashboard (frontend/)"] --> API
    Client["Client / CI / P06 Orchestrator"] -->|"X-EvalForge-Service-Token"| API["FastAPI /api/v1 (app/main.py)"]

    subgraph Backend["P04 Backend Architecture"]
        API --> Prompts["PromptService\n(families, versions, SHA-256 fingerprints,\nimmutability + IntegrityError guard)"]
        API --> Datasets["DatasetService\n(cases, suites, frozen snapshots,\nsecret_scanner.py)"]
        API --> Exec["ExecutionService & Runner\n(idempotency, budget reservation,\nExecutionTaskManager)"]
        Exec --> Tpl["Template Engine\n({{var}} typed validation)"]
        Exec --> Prov["Provider Adapters\nMock | OpenAI (redaction + pricing)"]
        Exec --> Assert["Assertion Engine (8 evaluators)\nexact_match, contains, not_contains,\nregex, json_validity, json_schema,\nrequired_keys, numeric_tolerance"]
        Prompts --> DB[("Async SQLAlchemy + Alembic (001-005)\nSQLite aiosqlite / PostgreSQL asyncpg\nDB Immutability Triggers")]
        Datasets --> DB
        Exec --> DB
    end
```

## 2. Actual Module Layout

| Path | Responsibility |
| :--- | :--- |
| `app/main.py` | FastAPI lifespan (`init_db()`, graceful task manager shutdown), correlation ID middleware (`X-Correlation-ID`), CORS middleware, RFC 7807 `ProblemDetails` exception handlers, root `/health`. |
| `app/api/deps.py` | DI providers + constant-time `verify_service_token` (rejects missing, malformed, invalid, and conflicting dual headers with `401`; fails closed `500` when blank). |
| `app/api/v1/` | `health.py`, `prompts.py` (mounted under both `/prompt-families` and `/prompts`), `datasets.py` (`/test-cases`, `/test-suites`, snapshots), `executions.py` (`/executions`, case results, attempts, assertions, events). |
| `app/core/config.py` | Pydantic Settings (`ENVIRONMENT`, `DATABASE_URL`, `SERVICE_TOKEN` with alias choices, fail-closed `production` validator). |
| `app/core/assertion/` | Registry, engine, typed context/results, and 8 deterministic evaluators. |
| `app/core/provider/` | Base protocol, HTTP client, mock adapter, OpenAI adapter, pricing, and output/token redaction. |
| `app/db/` | Async engine/session (`db/session.py`), declarative base, and ORM models (`prompt.py`, `dataset.py`, `execution.py`). |
| `app/services/` | `prompt_service.py`, `dataset_service.py`, `fingerprint_service.py`, `dataset_fingerprint_service.py`, `template_engine.py`, `secret_scanner.py`, `provider_service.py`, `assertion_service.py`, `execution_service.py`, `execution_runner_service.py`, `task_manager.py`. |
| `alembic/versions/` | `001_initial_prompt_registry` → `002_database_level_immutability_triggers` → `003_dataset_and_snapshot_registry` → `004_execution_persistence` → `005_idempotency_and_budget_reservations`. |
| `frontend/` | React 18 + Vite 6 + TypeScript + TanStack Query + Tailwind dashboard (`6` Vitest files, `12/12` passing). |

## 3. Data Integrity & Reproducibility Guarantees

- **Prompt & dataset fingerprinting:** Deterministic SHA-256 fingerprints across prompt templates/variable schemas and frozen snapshot contents.
- **Two-layer immutability:** Service pre-checks **plus** database-level triggers (`002_triggers`, `003_dataset`). `PromptService.update_prompt_version` translates concurrent `IntegrityError: IMMUTABILITY_VIOLATION` into `PromptImmutabilityViolationError` (`409`).
- **Idempotency & budget reservations:** `Idempotency-Key` header or body field returns `200` on identical replay and `409 IDEMPOTENCY_PAYLOAD_CONFLICT` on altered payload.
- **Secret scanning:** `secret_scanner.py` rejects credential-like patterns in test-case inputs with `422 SECRET_DETECTED_IN_INPUT`.

## 4. Ecosystem Integration Status (P01–P06)

Uses actual workspace numbering:

| Peer Service | Status | Evidence / Notes |
| :--- | :--- | :--- |
| **P01** `evalforge-rag-evaluation` (`:8000`) | **Proposed only** | No P01 client or endpoint in P04. Proposed: test RAG system-prompt templates against retrieved context variables. |
| **P02** `evalforge-hallucination-detector` (`:8001`) | **Proposed only** | No P02 client or endpoint in P04. Proposed: invoke P02 `POST /api/v1/verifications` as an optional post-execution factual-groundedness assertion plugin. |
| **P03** `evalforge-llm-as-a-judge` (`:8002`) | **Proposed only** | No P03 client or endpoint in P04. Proposed: invoke P03 `/evaluations/pointwise` or `/pairwise` for qualitative prompt A/B grading beyond deterministic assertions. |
| **P05** `evalforge-safety-redteam` (`:8004`) | **Proposed only** | No P05 client or endpoint in P04. Proposed: gate published prompt versions through P05 adversarial suites prior to promotion. |
| **P06** `evalforge-orchestrator` (`:8008`) | **Implemented (caller-side in P06), live HTTP not run in this session** | P06 contains `app/clients/p04_client.py` and `app/services/mapping/prompt_mapper.py`, mapping P04 execution results to `prompt_robustness_and_determinism` (`0.0–100.0%`) with `P04_SERVICE_TOKEN`. P06's `6` live P04 HTTP tests skipped because P04 was stopped during the session. *(Note: P06 currently lacks inbound auth on its own API.)* |
