# EvalForge Project 04 — Prompt Immutability Policy

**Authority:** Principal LLM Evaluation Architect & Database Reliability Engineer  
**System Name:** `evalforge-prompt-testing` (Project 04)  
**Status:** Mandatory Security & Governance Policy  

---

## 1. Principles

1. **Reproducibility Guarantee:** Any test suite run, regression comparison, or quality gate evaluation executed against a `PUBLISHED` prompt version must be 100% reproducible. If a prompt's templates or variable contracts could be modified in place, historic test results would become invalid.
2. **Fail-Closed Immutability:** Any attempted modification or deletion of a published prompt must be rejected immediately at the earliest possible boundary, preventing silent corruption.
3. **No In-Place Edits:** If changes are required to a prompt template or variable definitions, developers must create a new version (e.g. `1.1.0` or `2.0.0`).

---

## 2. Version Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> DRAFT : create_version()
    DRAFT --> DRAFT : update_version()
    DRAFT --> [*] : delete_version()
    DRAFT --> PUBLISHED : publish_version()
    PUBLISHED --> DEPRECATED : deprecate_version()
    DEPRECATED --> [*] : permanently archived
```

### 2.1 State Definitions
- **`DRAFT`:**
  - Editable: Messages, variables, change summary, and metadata can be updated.
  - Deletable: Draft versions can be deleted.
  - Testable: Can be rendered for dry-run validation.
- **`PUBLISHED`:**
  - Content Frozen: `messages_template`, `variable_definitions`, `prompt_fingerprint`, `version_number`, and `prompt_family_id` are permanently immutable.
  - Non-Deletable: Cannot be deleted under any circumstances.
  - Deprecatable: May only transition to `DEPRECATED`.
- **`DEPRECATED`:**
  - Locked: Retained for historical provenance and past test run analysis.
  - Non-Modifiable & Non-Deletable.

---

## 3. Enforcement Mechanisms

Immutability is enforced across three independent layers:

### Layer 1: Application Service Layer (`app/services/prompt_service.py`)
- Fast pre-validation before issuing SQL.
- Atomic conditional updates: `UPDATE ... WHERE status = 'DRAFT'` guarantees that concurrent publish calls cannot race or overwrite changes.
- `update_prompt_version`: Verifies `status == 'DRAFT'` before processing changes. If `status` is `PUBLISHED` or `DEPRECATED`, immediately raises `PromptImmutabilityViolationError`.
- `delete_prompt_version`: Verifies `status == 'DRAFT'`. Rejects deletion of published or deprecated versions.
- `delete_prompt_family`: Queries the database for published versions belonging to the family. Rejects family deletion if any published version exists.

### Layer 2: SQLAlchemy ORM Hook Layer (`app/db/models/prompt.py`)
- `@event.listens_for(PromptVersion, "before_update")`:
  - Inspects entity history during `session.flush()`.
  - If previous persisted state was `PUBLISHED`, checks for changes to content fields. Any unauthorized modification raises `PromptImmutabilityViolationError`.
  - If previous persisted state was `DEPRECATED`, rejects all modifications.
- `@event.listens_for(PromptVersion, "before_delete")`:
  - Rejects `session.delete()` calls on instances where `status` is `PUBLISHED` or `DEPRECATED`.

### Layer 3: Database Engine Triggers (`alembic/versions/002_database_level_immutability_triggers.py`)
- **SQLite Engine:** Native triggers (`trg_prompt_versions_immutable_update`, `trg_prompt_versions_immutable_delete`, `trg_prompt_families_immutable_delete`) using `SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION...')`.
- **PostgreSQL Engine:** PL/pgSQL functions raising `RAISE EXCEPTION`.
- Intercepts and strictly aborts direct raw SQL updates, deletes, Core updates, and external client modifications.

---

## 4. Error Responses

When an immutability violation occurs, the API returns an RFC 7807 error:

```json
{
  "error_code": "PROMPT_IMMUTABILITY_VIOLATION",
  "message": "Cannot update prompt version '1.0.0': version is PUBLISHED and immutable.",
  "details": {
    "version_id": "ver_01HXYZ2000000001",
    "status": "PUBLISHED"
  },
  "remediation": "Published and deprecated prompt versions are permanently immutable. Create a new draft version instead.",
  "correlation_id": "corr_01HXYZ9876543210"
}
```

