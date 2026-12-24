# Development Roadmap — P04 EvalForge Prompt Testing Framework

**Classification:** **Functional full-stack system (portfolio-ready in mock mode; NOT production-certified)**

## 1. Current Verified Capabilities
- Prompt family & version registry with DB triggers + concurrent `IntegrityError` mapping (`409`), frozen suite snapshots, `8` deterministic assertion evaluators, secret-leak input scanning (`422`), `Idempotency-Key` deduplication/conflict detection (`200`/`409`), budget reservations, constant-time auth with dual-header conflict rejection (`401`), React dashboard (`12/12` Vitest, `tsc --noEmit` clean), and `373/373` runnable backend tests passing.

## 2. Resolved Today (2026-12-25)
- Fixed `PromptService.update_prompt_version` to catch `IntegrityError: IMMUTABILITY_VIOLATION` and raise `PromptImmutabilityViolationError`.
- Fixed `verify_service_token` to reject conflicting or malformed dual auth headers (`401`).
- Hardened `.gitignore` (`frontend/node_modules/`, `frontend/dist/`, `frontend/.env`), aligned `.env.example`, and corrected `README.md` API examples and evaluator list.

## 3. Remaining Gaps & Defects
- **Overly permissive CORS:** `app/main.py` allows `allow_origins=["*"]` with `allow_credentials=True`.
- **Intermittent async SQLite refresh race:** Observed once in `test_execution_api_cases_pagination_and_filters` before passing cleanly on subsequent runs; audit `execution_runner_service.py` session scoping.
- **No live PostgreSQL or OpenAI validation** in this environment (`30` PG + `1` OpenAI test skipped).
- **No Python static type checker (`mypy`/`pyright`), no non-root hardened `Dockerfile`, no pinned hash lockfile, no TLS/rate limiting/metrics.**
- **Existing local dev DB (`evalforge_prompt_test.db`)** was initialized without `alembic_version`; ensure deployment scripts always use `alembic upgrade head`.

## 4. Next Three Milestones
1. **Harden API, CI & Container:** Restrict CORS origins, add PostgreSQL service container + `mypy` to `.github/workflows/ci.yml` (executing all 30 live PG tests), and upgrade `Dockerfile` to non-root multi-stage digest-pinned build with hash-locked dependencies.
2. **Eliminate async session flakiness & add observability:** Audit async SQLAlchemy session refresh paths, add structured metrics/OpenTelemetry tracing, and move background execution to an external worker queue (e.g., ARQ/Celery) for multi-worker deployments.
3. **Semantic & ecosystem assertion plugins:** Add optional P02 factual-groundedness and P03 qualitative rubric assertion adapters (explicitly opt-in, preserving deterministic baseline mode) plus live multi-provider benchmark regression suites.
