# EvalForge Project 04 — Phase 1 Implementation Report
## Core Infrastructure & Immutable Prompt Registry

**Date:** 2026-11-09  
**System Name:** `evalforge-prompt-testing` (Project 04)  
**Status:** COMPLETE  
**Port:** 8003  
**Target Engines:** SQLite 3.38+ (aiosqlite) / PostgreSQL 15+ (asyncpg)  

---

## 1. Executive Summary

Phase 1 of **EvalForge Project 04 (`evalforge-prompt-testing`)** establishes the production-conscious foundation for prompt versioning, validation, rendering, and immutable publication. 

The implementation delivers:
1. **Zero-Coupling Repository Architecture:** An entirely independent repository, virtual environment, and runtime package with zero dependencies on Projects 01, 02, or 03.
2. **Dual-Engine Persistence Layer:** SQLAlchemy 2.0 async engine supporting SQLite (`sqlite+aiosqlite`) for local development/testing and PostgreSQL (`postgresql+asyncpg`) for production, with complete Alembic migrations.
3. **Core Domain Entities:** `PromptFamily` and `PromptVersion` with prefixed UUID identifiers (`pmt_...`, `ver_...`), unique slugging, multi-role message templating, and typed variable schemas.
4. **Declarative Template Rendering Engine:** Safe variable substitution (`{{ var }}`) strictly evaluating variables as data, completely free of Jinja2 control-flow vulnerabilities or code execution, with strict type checking.
5. **Canonical Fingerprinting:** Deterministic SHA-256 algorithm with `PROMPT_V1:` prefix over canonical JSON serialization.
6. **Two-Tier Immutability Architecture:** Defense-in-depth immutability enforced both at the service layer and through SQLAlchemy ORM event listeners (`before_update`, `before_delete`).
7. **REST API & RFC 7807 Compliance:** 12 FastAPI endpoints running on port 8003 with distributed correlation tracking (`X-Correlation-ID`) and standardized Problem Details error envelopes.

---

## 2. Directory Layout

```text
evalforge-prompt-testing/
├── alembic.ini
├── pyproject.toml
├── README.md
├── .env.example
├── .gitignore
├── alembic/
│   ├── env.py
│   ├── script.py.mako
│   └── versions/
│       └── 001_initial_prompt_registry.py
├── app/
│   ├── __init__.py
│   ├── main.py
│   ├── api/
│   │   ├── __init__.py
│   │   ├── deps.py
│   │   └── v1/
│   │       ├── __init__.py
│   │       ├── health.py
│   │       └── prompts.py
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   ├── exceptions.py
│   │   └── logging.py
│   ├── db/
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── session.py
│   │   └── models/
│   │       ├── __init__.py
│   │       └── prompt.py
│   ├── schemas/
│   │   ├── __init__.py
│   │   ├── common.py
│   │   └── prompt.py
│   └── services/
│       ├── __init__.py
│       ├── fingerprint_service.py
│       ├── prompt_service.py
│       └── template_engine.py
├── docs/
│   ├── PHASE_1_IMPLEMENTATION.md
│   ├── PHASE_1_TEST_REPORT.md
│   ├── PROMPT_FINGERPRINT_SPECIFICATION.md
│   └── PROMPT_IMMUTABILITY_POLICY.md
└── tests/
    ├── __init__.py
    ├── conftest.py
    ├── test_prompt_api.py
    ├── test_prompt_edge_cases.py
    ├── test_prompt_fingerprinting.py
    ├── test_prompt_immutability.py
    ├── test_prompt_models.py
    ├── test_prompt_rendering.py
    ├── test_prompt_schemas.py
    └── test_prompt_service.py
```

---

## 3. Database Architecture & Migrations

### 3.1 Entity Models
- **`PromptFamily` (`prompt_families`):**
  - `id`: `VARCHAR(36)` Primary Key (e.g. `pmt_01H...`)
  - `slug`: `VARCHAR(128)` Unique Index, lowercase alphanumeric and hyphens
  - `name`: `VARCHAR(255)` Non-null descriptive name
  - `description`: `TEXT` Optional documentation
  - `tags`: `JSON` Array of categorization strings
  - `created_at`, `updated_at`: `TIMESTAMP WITH TIME ZONE`
  - Relationship `versions` with cascade delete for draft versions.
- **`PromptVersion` (`prompt_versions`):**
  - `id`: `VARCHAR(36)` Primary Key (e.g. `ver_01H...`)
  - `prompt_family_id`: `VARCHAR(36)` Foreign Key referencing `prompt_families.id`
  - `version_number`: `VARCHAR(32)` Non-null version identifier
  - `status`: `VARCHAR(16)` Lifecycle status (`DRAFT`, `PUBLISHED`, `DEPRECATED`)
  - `prompt_fingerprint`: `VARCHAR(96)` SHA-256 canonical fingerprint
  - `messages_template`: `JSON` Array of `{role, template}` objects
  - `variable_definitions`: `JSON` Array of `{name, type, is_required, default, description}` objects
  - `change_summary`: `TEXT`
  - `created_at`, `published_at`: `TIMESTAMP WITH TIME ZONE`
  - Unique Constraint: `(prompt_family_id, version_number)`

### 3.2 Dual-Engine Support
- **SQLite Engine:** Tested locally and in automated pytest runs via `aiosqlite`. Uses `connect_args={"check_same_thread": False}` and `StaticPool` for in-memory isolation.
- **PostgreSQL Engine:** Production configured via `asyncpg`. Schema migrations use standard JSON / JSONB dialect mappings and timestamp constraints.
- **Alembic Migration:** `001_initial_prompt_registry.py` defines tables, indexes, unique constraints, and foreign keys. Verified with `alembic check` and static SQL generation.

---

## 4. Declarative Template Engine

The template engine in `app/services/template_engine.py` implements:
- **Strict Placeholder Extraction:** Matches `{{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*}}`.
- **Pre-Execution Coverage Validation:** Any placeholder appearing in message templates that is not explicitly defined in `variable_definitions` raises `UndeclaredVariableError`.
- **Runtime Resolution & Type Safety:**
  - `string`: Must be `str`.
  - `number`: Must be `int` or `float` (booleans are strictly excluded).
  - `boolean`: Must be `bool` (formatted as `"true"` or `"false"`).
  - `json`: Must be `dict` or `list` (serialized via `json.dumps(..., ensure_ascii=False)`).
- **Injection Safety:** Single-pass regex substitution guarantees that input values containing `{{ ... }}` or adversarial instructions are never recursively parsed or executed.
- **Token Estimation Heuristic:** Deterministic token estimator based on character length heuristics.

---

## 5. Canonical Fingerprinting

Implements the specification defined in `docs/PROMPT_FINGERPRINT_SPECIFICATION.md`:
1. Normalizes line endings (`\r\n` -> `\n`).
2. Normalizes message roles to lowercase.
3. Sorts variable definitions deterministically by `name`.
4. Serializes to canonical JSON (`sort_keys=True`, `separators=(',', ':')`).
5. Computes SHA-256 digest formatted with `PROMPT_V1:` prefix.

---

## 6. Two-Tier Immutability Architecture

1. **Service Layer (`PromptService`):**
   - Prevents updating any version whose status is `PUBLISHED` or `DEPRECATED`.
   - Prevents deleting any version whose status is `PUBLISHED` or `DEPRECATED`.
   - Prevents deleting a `PromptFamily` if it contains published versions.
   - Restricts publishing only to `DRAFT` versions.
   - Enforces valid lifecycle transitions: `DRAFT -> PUBLISHED -> DEPRECATED`.
2. **ORM Event Layer (`app/db/models/prompt.py`):**
   - `@event.listens_for(PromptVersion, "before_update")`: Inspects target instance history. If previous state was `PUBLISHED` or `DEPRECATED`, any mutation to content (`messages_template`, `variable_definitions`, `prompt_fingerprint`) raises `PromptImmutabilityViolationError`.
   - `@event.listens_for(PromptVersion, "before_delete")`: Any `session.delete()` on a published or deprecated version raises `PromptImmutabilityViolationError`.

---

## 7. REST API Endpoints

The API is served under `/api/v1` on port 8003:

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health` & `/api/v1/health` | Service health status and version |
| `POST` | `/api/v1/prompt-families` | Create prompt family entity |
| `GET` | `/api/v1/prompt-families` | List prompt families with search/tags |
| `GET` | `/api/v1/prompt-families/{id}` | Get family by ID or slug |
| `PATCH` | `/api/v1/prompt-families/{id}` | Update family metadata |
| `DELETE` | `/api/v1/prompt-families/{id}` | Delete family (draft only) |
| `POST` | `/api/v1/prompt-families/{id}/versions` | Create draft prompt version |
| `GET` | `/api/v1/prompt-families/{id}/versions` | List versions for family |
| `GET` | `/api/v1/prompt-families/{id}/versions/{v}` | Get prompt version details |
| `PATCH` | `/api/v1/prompt-families/{id}/versions/{v}` | Update draft prompt version |
| `DELETE` | `/api/v1/prompt-families/{id}/versions/{v}` | Delete draft prompt version |
| `POST` | `/api/v1/prompt-families/{id}/versions/{v}/publish` | Publish version (freezes content) |
| `POST` | `/api/v1/prompt-families/{id}/versions/{v}/deprecate` | Mark published version deprecated |
| `POST` | `/api/v1/prompt-families/{id}/versions/{v}/render` | Dry-run template render |
| `POST` | `/api/v1/prompt-families/{id}/versions/{v}/validate-variables` | Validate variables against schema |

*Note: All `/api/v1/prompt-families` endpoints are also aliased under `/api/v1/prompts` for full client interoperability.*

