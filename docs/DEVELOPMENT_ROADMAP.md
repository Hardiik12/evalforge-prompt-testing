# Development Roadmap — P04 EvalForge Prompt Testing Framework

**Classification:** **Functional full-stack system (backend + React dashboard; NOT production-certified)**

## 1. Current Verified Capabilities
- Prompt family & version registry with DB immutability triggers, frozen suite snapshots, deterministic multi-type assertions, secret-leak input scanning, async execution persistence, idempotency & budget checks, React dashboard (`12/12` Vitest tests), and constant-time service-token auth.

## 2. Missing Functionality & Known Defects
- **Async SQLite race conditions (observed 2026-12-25):** Full suite produced 2 intermittent failures under SQLite concurrency (`test_concurrent_publish_racing_with_draft_update` should catch `IntegrityError` containing `IMMUTABILITY_VIOLATION` and translate it to `PromptImmutabilityViolationError`; `test_execution_api_cases_pagination_and_filters` hit a session refresh race).
- **Overly permissive CORS:** `app/main.py` configures `allow_origins=["*"]` with `allow_credentials=True`.
- **Live PostgreSQL & live OpenAI validation** not verified in this environment (30 PG + 1 OpenAI test skipped).
- **No non-root container user or pinned hash-locked dependencies** in `Dockerfile`.
- **No TLS, rate limiting, secret rotation, or Prometheus/OTel metrics.**

## 3. Improvements by Area
- **Architecture:** Translate DB trigger `IntegrityError` to `PromptImmutabilityViolationError` cleanly; harden async SQLAlchemy session handling.
- **Model & Evaluation:** Add semantic similarity / rubric-assisted assertion plugins and multi-provider adapters (Anthropic, local vLLM/Ollama) with cost tracking.
- **Security:** Replace wildcard CORS with explicit origin allowlist; add non-root `appuser` to `Dockerfile` and pinned lockfile.
- **Performance & Scalability:** External worker pool (Celery/ARQ/Temporal) for large suite executions on PostgreSQL.
- **Deployment:** Private GitHub repo, CI with PostgreSQL service container, digest-pinned images behind TLS ingress.

## 4. Real-World Use Cases & Target Users
- Prompt/LLM engineers treating prompts as versioned code in CI/CD, SaaS product teams gating prompt releases against regression suites, and QA teams validating structured JSON outputs.

## 5. Next Three Milestones
1. **Fix the 2 async race issues** (`IntegrityError` mapping + session refresh lifecycle) so the full suite passes deterministically 100%.
2. **Run all 30 PostgreSQL tests in CI** via a GitHub Actions Postgres service container and restrict CORS origins.
3. **Harden `Dockerfile` (non-root + lockfile)** and add multi-provider live regression smoke suites.
