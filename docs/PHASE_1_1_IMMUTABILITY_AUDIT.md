# EvalForge Project 04 — Phase 1.1 Immutability Audit

**System Name:** `evalforge-prompt-testing` (Project 04)  
**Role:** Principal Database Reliability Engineer & Application Security Auditor  
**Date:** 2026-11-09  

---

## 1. Forensic Audit of Phase 1 Immutability

In Phase 1, immutability was enforced using two SQLAlchemy ORM event listeners:
1. `@event.listens_for(PromptVersion, "before_update")`
2. `@event.listens_for(PromptVersion, "before_delete")`

### Identified Gaps:
| Access Vector | Phase 1 Behavior | Phase 1 Vulnerability Assessment |
|---|---|---|
| **ORM Instance Update** (`session.add(v)`) | Blocked | Enforced by ORM event listener |
| **ORM Bulk Update** (`update(PromptVersion)...`) | **ALLOWED** | **CRITICAL GAP:** Bypasses mapper instance events |
| **SQLAlchemy Core Update** (`conn.execute(stmt)`) | **ALLOWED** | **CRITICAL GAP:** Bypasses ORM completely |
| **Direct Raw SQL** (`UPDATE prompt_versions...`) | **ALLOWED** | **CRITICAL GAP:** Bypasses all Python code |
| **External Database Session / CLI** | **ALLOWED** | **CRITICAL GAP:** No database engine protection |

---

## 2. Hardened Architecture (Phase 1.1)

To achieve true defense-in-depth, Phase 1.1 implements a **Three-Tier Immutability Architecture**:

```mermaid
flowchart TD
    Req[Client Request / Mutation Attempt] --> L1[Layer 1: PromptService Application Pre-Check]
    L1 --> L2[Layer 2: SQLAlchemy ORM Unit-of-Work Events]
    L2 --> L3[Layer 3: Native Database Engine Triggers]
    L3 --> DB[(Database Storage)]
```

### Layer 1: Application Service (`app/services/prompt_service.py`)
- Fast rejection before issuing SQL.
- Atomic conditional updates: `UPDATE ... WHERE status = 'DRAFT'` guarantees race safety.

### Layer 2: SQLAlchemy ORM Event Hooks (`app/db/models/prompt.py`)
- Intercepts in-memory ORM object mutations during `session.flush()`.

### Layer 3: Native Database Triggers (`alembic/versions/002_database_level_immutability_triggers.py`)
- **SQLite:** Implemented via `BEFORE UPDATE` and `BEFORE DELETE` triggers using `SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION...')`.
- **PostgreSQL:** Implemented via PL/pgSQL functions raising `RAISE EXCEPTION`.
- Intercepts and blocks ALL access vectors: bulk updates, Core statements, raw SQL, and external CLI sessions.

---

## 3. SQLite Database-Level Verification Results

Verified live in `tests/test_database_triggers.py`:

```python
# Raw SQL update test
raw_sql = text("UPDATE prompt_versions SET messages_template = :t WHERE id = :id")
await db_session.execute(raw_sql, {"t": "...", "id": published_version.id})
# Result: sqlite3.IntegrityError: IMMUTABILITY_VIOLATION (BLOCKED)

# Raw SQL delete test
raw_delete = text("DELETE FROM prompt_versions WHERE id = :id")
await db_session.execute(raw_delete, {"id": published_version.id})
# Result: sqlite3.IntegrityError: IMMUTABILITY_VIOLATION (BLOCKED)

# Core Bulk update test
stmt = update(PromptVersion).where(PromptVersion.id == v.id).values(version_number="9.9.9")
await db_session.execute(stmt)
# Result: sqlite3.IntegrityError: IMMUTABILITY_VIOLATION (BLOCKED)

# Family delete test with published child versions
raw_fam_del = text("DELETE FROM prompt_families WHERE id = :id")
await db_session.execute(raw_fam_del, {"id": family.id})
# Result: sqlite3.IntegrityError: IMMUTABILITY_VIOLATION (BLOCKED)
```

---

## 4. Permitted Lifecycle Transitions

1. **`DRAFT -> PUBLISHED`:** Permitted via `PromptService.publish_prompt_version`. Freezes all content and schema attributes.
2. **`PUBLISHED -> DEPRECATED`:** Permitted. Triggers verify that `messages_template`, `variable_definitions`, `prompt_fingerprint`, `version_number`, and `prompt_family_id` remain strictly unchanged.
3. **`DEPRECATED -> Any`:** Strictly forbidden. Triggers abort all updates to deprecated versions.

