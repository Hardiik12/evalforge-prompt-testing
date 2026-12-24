# EvalForge Project 04 — Prompt Testing Framework

**Service Identifier:** `evalforge-prompt-testing` (`P04`)  
**Canonical Port:** `8003`  
**Quality Dimension:** Prompt Robustness and Determinism (`prompt_robustness_and_determinism`, `0.0 – 100.0%`)  
**GitHub Repository:** `https://github.com/Hardiik12/evalforge-prompt-testing`  
**Maturity Classification:** **Functional full-stack system (mock mode verified; NOT production-certified)**

---

## 1. Overview

EvalForge P04 treats prompts as versioned, immutable artifacts tested against frozen test-suite snapshots using deterministic assertion evaluators. It provides:

- **FastAPI async backend** (`aiosqlite` / `asyncpg`) with `56` routes under `/api/v1` (prompts, prompt families, test cases, test suites, snapshots, executions, case results, attempts, assertions, events) and RFC 7807 `ProblemDetails` error responses.
- **Database-enforced immutability (`alembic` `001`–`005`):** SQLite and PostgreSQL triggers block in-place modification of published/deprecated prompt versions, frozen suite snapshots, and terminal execution runs.
- **Deterministic Assertion Engine (`app/core/assertion/evaluators/`):**
  - `exact_match`
  - `contains`
  - `not_contains`
  - `regex`
  - `json_validity`
  - `json_schema`
  - `required_keys`
  - `numeric_tolerance`
- **Provider adapters & safety controls (`app/core/provider/`, `app/services/secret_scanner.py`):** Deterministic mock adapter and OpenAI adapter (requires `OPENAI_API_KEY` for live tests), redaction utilities, and input secret scanning (`422 SECRET_DETECTED_IN_INPUT`).
- **Idempotency & budget guards:** `Idempotency-Key` deduplication (`200` replay, `409 IDEMPOTENCY_PAYLOAD_CONFLICT` on payload mismatch) and atomic budget reservations.
- **React / Vite / TypeScript dashboard (`frontend/`):** Overview, launcher, execution details, case drawer, and polling UI.
- **Zero-trust service auth (`app/api/deps.py`):** Constant-time `X-EvalForge-Service-Token` / `Authorization: Bearer <token>` verification, conflicting dual-header rejection (`401`), and fail-closed `production` credential validation.

---

## 2. Quick Start

### Backend
```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env
python -m alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8003 --reload
```

### Frontend Dashboard
```bash
cd frontend
npm ci
npm run dev
```

### Public Health Probes & OpenAPI Docs
- `GET http://localhost:8003/health` → `{"status": "ok", "service": "evalforge-prompt-testing", "version": "0.1.0"}`
- `GET http://localhost:8003/api/v1/health` → `200 OK`
- Swagger UI: `http://localhost:8003/docs` | ReDoc: `http://localhost:8003/redoc`

---

## 3. Environment Configuration (`.env.example`)

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `ENVIRONMENT` | `development` | Set `production` to reject default/insecure `SERVICE_TOKEN` |
| `DATABASE_URL` | `sqlite+aiosqlite:///./evalforge_prompt_test.db` | Async SQLite or PostgreSQL (`asyncpg`) URL |
| `SERVICE_TOKEN` | `dev_secret_token_123` | Dev placeholder only (aliases: `EVALFORGE_SERVICE_TOKEN`, `P04_SERVICE_TOKEN`, `SERVICE_SECRET_TOKEN`) |
| `HOST` / `PORT` | `0.0.0.0` / `8003` | Bind host and port |
| `LOG_LEVEL` | `INFO` | Application log verbosity |

---

## 4. Verified End-to-End API Workflow

All `/api/v1/*` routes except `/api/v1/health` require `X-EvalForge-Service-Token` or `Authorization: Bearer`.

```bash
TOKEN="dev_secret_token_123"
BASE="http://localhost:8003/api/v1"

# 1. Create prompt family (201)
curl -s -X POST "$BASE/prompt-families" -H "X-EvalForge-Service-Token: $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"slug":"smoke-greeting","name":"Smoke Greeting","description":"Example family"}'

# 2. Create draft prompt version (201) — note field name is "template"
curl -s -X POST "$BASE/prompt-families/<family_id>/versions" -H "X-EvalForge-Service-Token: $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "version_number": "1.0.0",
    "change_summary": "Initial version",
    "messages": [{"role": "user", "template": "Say hello to {{name}}"}],
    "variable_definitions": [{"name": "name", "type": "string", "is_required": true}]
  }'

# 3. Publish prompt version (200, becomes immutable)
curl -s -X POST "$BASE/prompt-families/<family_id>/versions/<version_id>/publish" \
  -H "X-EvalForge-Service-Token: $TOKEN"

# 4. Create test case (201), suite (201), attach case (201, "case_id"), create snapshot (201)
# 5. Create execution run (201, status "QUEUED")
curl -s -X POST "$BASE/executions" -H "X-EvalForge-Service-Token: $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "prompt_version_id": "<version_id>",
    "snapshot_id": "<snapshot_id>",
    "provider": "mock",
    "model": "deterministic-v1",
    "auto_start": false
  }'
```

---

## 5. Verification Commands & Latest Results (2026-12-25)

```bash
python -m ruff check app tests                       # All checks passed!
python -m pytest tests/ -rs -q                       # 373 passed, 31 skipped in 30.68s (0 failed)
python -m alembic upgrade head                       # 001_initial -> 005_idempotency (head)
cd frontend && npx tsc --noEmit                      # TSC_NOEMIT_OK
cd frontend && npm run build && npm test -- --run    # Built cleanly; 6 files, 12/12 passed
```

---

## 6. Known Limitations

1. **Deterministic assertions only:** Lexical/JSON/regex checks do not measure semantic quality (pair with P03 LLM-as-a-Judge).
2. **Offline skips:** `30` live PostgreSQL tests and `1` live OpenAI smoke test skip when those external dependencies are unavailable.
3. **Async SQLite concurrency:** An earlier full-suite pass observed a transient `InvalidRequestError` refresh race in `test_execution_api_cases_pagination_and_filters` under SQLite; PostgreSQL is recommended for concurrent workloads.
4. **Security & container follow-ups:** `app/main.py` sets wildcard CORS with `allow_credentials=True`; `Dockerfile` is single-stage, unpinned, and runs as `root` with no hash lockfile, TLS, or rate limiting.
5. **Existing local dev DB:** `evalforge_prompt_test.db` lacks an `alembic_version` table (created via `init_db()` / `create_all`). Fresh databases should be initialized with `alembic upgrade head`.

---

## 7. Documentation Index

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Actual layout, triggers, evaluators, frontend, and P01–P06 integration matrix
- [docs/PROJECT_COMPLETION_REPORT.md](docs/PROJECT_COMPLETION_REPORT.md) — Changes, fixes, and verified QA evidence
- [docs/DEVELOPMENT_ROADMAP.md](docs/DEVELOPMENT_ROADMAP.md) — Maturity classification and next three milestones
- [docs/RELEASE_AUDIT.md](docs/RELEASE_AUDIT.md) — Security, synthetic fixtures, exclusions, and push verification
