# EvalForge Project 04 — Prompt Testing Framework

**Service Identifier:** `PROJECT_04_PROMPT_TESTING`  
**Canonical Network Port:** `8003`  
**Quality Dimension:** Prompt Robustness and Determinism (`prompt_robustness_and_determinism`)  
**Ecosystem Role:** Prompt Regression Testing, Template Parameterization & Assertion Engine  

---

## 1. Project Purpose
The Prompt Testing Framework automates behavioral testing, regression validation, and assertion checking for prompt templates across parameterized test case matrices.

## 2. Problem Statement
Prompt engineering is vulnerable to silent regressions: small changes to instructions, system prompts, or upstream variables can break structured JSON outputs, trigger invalid syntax, or degrade response latency. This engine treats prompts as versioned code artifacts, executing test suites with deterministic assertions before prompts ship to production.

## 3. Key Features
- **Prompt Family & Versioning:** Tracks prompt templates across versions with cryptographic fingerprinting.
- **Multi-Type Assertion Engine:** Executes deterministic behavioral checks:
  - Regex pattern matching (`regex_match`)
  - JSON schema conformity (`json_schema_valid`)
  - Exact lexical inclusion/exclusion (`contains`, `not_contains`)
  - Response length invariants (`max_length`, `min_length`)
- **Execution Profiling:** Captures token consumption estimates and latency percentiles ($p50$, $p95$).
- **Frozen Test Suite Snapshots:** Locks test case collections into immutable snapshots to guarantee reproducible regression runs.
- **Zero-Trust HTTP Authentication:** Constant-time token verification via `X-EvalForge-Service-Token` or `Authorization: Bearer <token>`.

## 4. Architecture
```
                  ┌─────────────────────────────────────────┐
                  │          FastAPI HTTP Interface         │
                  │   (Port 8003 / deps: verify_service_token)│
                  └────────────────────┬────────────────────┘
                                       │
                  ┌────────────────────┴────────────────────┐
                  │             Prompt Runner               │
                  │  ┌───────────────┐   ┌────────────────┐ │
                  │  │Template Engine│   │Assertion Engine│ │
                  │  │(Param Inject) │   │ (Regex / JSON) │ │
                  │  └───────────────┘   └────────────────┘ │
                  └────────────────────┬────────────────────┘
                                       │
                        ┌──────────────┴──────────────┐
                        │    Async Database Layer     │
                        │ (evalforge_prompt_test.db)  │
                        │ Prompts, Suites, Executions │
                        └─────────────────────────────┘
```

## 5. Technology Stack
- **Framework:** FastAPI / AnyIO / Uvicorn (ASGI)
- **Language:** Python 3.11+
- **Data Layer:** SQLAlchemy Async (aiosqlite / asyncpg) / Alembic
- **Validation:** Pydantic v2 & Pydantic-Settings
- **Testing:** Pytest / AsyncClient / AnyIO

## 6. Repository Structure
```
evalforge-prompt-testing/
├── app/
│   ├── api/
│   │   ├── deps.py              # Service authentication dependency
│   │   └── v1/                  # /prompts, /test-suites, /executions
│   ├── core/
│   │   └── config.py            # Settings with production validation
│   ├── db/                      # Async database session and engine
│   ├── models/                  # Prompt, TestCase, Execution SQLAlchemy models
│   ├── runners/                 # Model execution adapters (Mock / Live)
│   └── services/                # Assertion evaluation and snapshot services
├── alembic/                     # Database migration versions
├── tests/                       # 403 unit & integration tests (100% pass)
├── Dockerfile                   # Container definition (Exposes 8003)
├── pyproject.toml               # Poetry/pip build specification
└── README.md                    # Service documentation
```

## 7. Prerequisites
- Python 3.11 or 3.12
- SQLite 3.35+ or PostgreSQL 14+
- (Optional) Docker 24.0+

## 8. Installation Instructions
```bash
cd evalforge-prompt-testing
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

## 9. Environment Configuration
| Variable | Default | Purpose |
|---|---|---|
| `ENVIRONMENT` | `development` | Setting to `production` enforces fail-closed token validation |
| `DATABASE_URL` | `sqlite+aiosqlite:///./evalforge_prompt_test.db` | Async connection string |
| `SERVICE_TOKEN` | `dev_secret_token_123` | Inbound service authentication secret |
| `LOG_LEVEL` | `INFO` | Application log verbosity |

## 10. Local Startup Instructions
```bash
uvicorn app.main:app --host 0.0.0.0 --port 8003 --reload
```
Public health probe: `curl http://localhost:8003/health`

## 11. API Documentation Links
- Swagger UI: `http://localhost:8003/docs`
- ReDoc: `http://localhost:8003/redoc`

## 12. Test Commands
```bash
# Run complete test suite (403 tests)
pytest tests/ -v

# Run assertion and security tests specifically
pytest tests/test_service_auth.py tests/test_assertion_evaluators_regex_and_security.py -v
```

## 13. Example Request and Response
### Request (`POST /api/v1/executions`)
```bash
curl -X POST http://localhost:8003/api/v1/executions \
  -H "Content-Type: application/json" \
  -H "X-EvalForge-Service-Token: dev_secret_token_123" \
  -d '{
    "prompt_family_id": "pmt_clinical_v1",
    "prompt_version": "1.0",
    "suite_id": "suite_regression_core",
    "provider_config": {
      "provider": "mock",
      "model": "deterministic-v1"
    }
  }'
```
### Response (HTTP 200 OK)
```json
{
  "execution_id": "p04_exec_3c8a",
  "pass_rate": 100.0,
  "passed_assertions": 4,
  "total_assertions": 4,
  "status": "COMPLETED",
  "latency_p50_ms": 14.2,
  "latency_p95_ms": 28.5,
  "cost_estimate_usd": 0.0001
}
```

## 14. Known Limitations
- Assertion checks test deterministic syntax and lexical patterns; semantic nuance must be evaluated in tandem with P03 (LLM Judge).
- 31 test cases in the test suite are skipped during offline runs because they require active external LLM credentials or live databases.

## 15. Relationship to the Broader EvalForge Ecosystem
In the unified evaluation model, P04 outputs map directly to `prompt_robustness_and_determinism` on a `0.0 - 100.0%` scale. When executing mock target adapters, the Orchestrator marks this dimension as `SIMULATED` to maintain scientific transparency.
