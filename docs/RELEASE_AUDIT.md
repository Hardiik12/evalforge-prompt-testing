# Release Audit — P04 EvalForge Prompt Testing Framework

**Date:** 2026-12-25  
**Local Directory:** `evalforge-prompt-testing`  
**GitHub Remote:** `https://github.com/Hardiik12/evalforge-prompt-testing.git` (`public`, empty `size: 0` verified via API & `ls-remote`)  
**Audit Verdict:** **PASS for baseline code release (`0` real secrets, `0` DBs, `0` personal paths, `0` P02 corpus overlap, `373/373` runnable tests pass); recommend switching GitHub repo to Private.**

---

## 1. Security, Privacy & Data Hygiene Audit

- **Secret scan (tracked files):** `SUSPICIOUS_NON_SYNTHETIC_SECRETS: []` (`0` real credentials). Pattern hits exist only in `tests/` (`12` files — intentional secret-scanner and redaction unit test fixtures, including dummy PEM markers) and `docs/PHASE_3_2_PROVIDER_ABSTRACTION_REPORT.md` (synthetic doc examples).
- **Personal workstation paths:** `0` `/Users/hardik` hits in tracked files. Six historical docs containing `/Users/...` links remain untracked and preserved locally.
- **P02 corpus overlap:** `0` verbatim P02 `benchmark/corpus_v2/*.txt` sentences (`>=50` chars) anywhere in P04.
- **Oversized files:** `0` tracked files `> 200 KB`.
- **Excluded local artifacts (preserved on disk):** `evalforge_prompt_test.db` (`856K`), `frontend/node_modules/`, `frontend/dist/`, `.venv/`, `.pytest_cache/`, `.ruff_cache/`, and `6` historical `docs/` reports containing `/Users/...` paths.

## 2. Code Security & Engineering Findings

| Severity | File | Status / Finding |
| :---: | :--- | :--- |
| **Fixed** | `app/services/prompt_service.py` | Concurrent `publish` vs `update` leaked raw SQLite `IntegrityError: IMMUTABILITY_VIOLATION`; now rolls back and raises `PromptImmutabilityViolationError` (`409`). |
| **Fixed** | `app/api/deps.py` | Conflicting or malformed `Authorization` header was ignored when `X-EvalForge-Service-Token` was valid; now rejected with `401` (covered by new test). |
| **Fixed** | `.gitignore` | Added `frontend/node_modules/`, `frontend/dist/`, `frontend/.env`, `.venv-*`, key/cert patterns. |
| **Medium** | `app/main.py` | `CORSMiddleware` sets `allow_origins=["*"]` with `allow_credentials=True` (open follow-up). |
| **Medium** | `Dockerfile` | Single-stage unpinned `python:3.11-slim` running as `root` with no hash-locked dependency file. |
| **Low** | Local `evalforge_prompt_test.db` | Contains no `alembic_version` table (created via `init_db()` / `create_all`). Fresh deployments should run `alembic upgrade head`. |

## 3. Verification Evidence (2026-12-25)

| Check | Exact Result |
| :--- | :--- |
| Ruff (`app tests`) | `All checks passed!` |
| Pytest full suite (`tests/`) | `373 passed, 31 skipped in 30.68s` (`0` failed, `0` warnings; `30` PG + `1` live OpenAI skipped) |
| Alembic (`upgrade head` on temp SQLite DB) | `001_initial` → `002_triggers` → `003_dataset` → `004_execution` → `005_idempotency (head)` |
| Frontend typecheck (`npx tsc --noEmit`) | `TSC_NOEMIT_OK` *(Python `mypy`/`pyright` not installed in `.venv`)* |
| Frontend build & tests | `vite build` clean (`9.30s`); Vitest `6` files, `12/12` passed |
| Dependency check (`pip check`) | `No broken requirements found.` |
| API smoke workflow (temp Alembic DB) | `/health` `200`, unauth `401`, conflicting dual auth `401`, create family `201`, create version `201`, publish `200`, create test case `201`, create suite `201`, add case `201`, create snapshot `201`, create execution `201` (`QUEUED`) |
| Docker build | Not run — Docker daemon socket unavailable on 2026-12-25 |

## 4. Note on Public Remote & Push Protection

`Hardiik12/evalforge-prompt-testing` is currently **`public`** and empty (`size: 0`). Because `tests/test_secret_scanning_comprehensive.py` and `tests/test_dataset_import_adversarial.py` intentionally contain synthetic token-shaped patterns to test secret scanning, GitHub Push Protection may inspect or flag them when pushing. Switching the repository to **Private** is recommended regardless; never commit real keys or bypass genuine secret alerts.
