# EvalForge Project 04 — Phase 1.2: Trigger Transition Matrix

**Repository:** `evalforge-prompt-testing`  
**Milestone:** Phase 1.2 — Final Integrity Closure & PostgreSQL Validation  
**Date:** November 2026  
**Auditor:** Independent Database Reliability Auditor & Cryptographic Provenance Engineer  

---

## 1. Executive Summary

This document defines and validates the state transition matrix for `PromptVersion` entities and their parent `PromptFamily` containers across both **SQLite 3.38+** and **PostgreSQL 15+** (tested live on PostgreSQL 18.3).

To guarantee strict immutability, data integrity is enforced by **native database triggers** rather than application-layer checks alone. This prevents accidental or malicious data modification via direct SQL queries, administrative tooling, or ORM bypasses.

---

## 2. Trigger Transition Matrix (16 State Transitions)

The table below outlines all possible `OLD.status` → `NEW.status` transitions, column mutations, and table operations, along with the expected and verified database trigger response.

| ID | Initial State (`OLD.status`) | Target State (`NEW.status`) | Column Mutations | SQLite Trigger Action | PostgreSQL Trigger Action | Status |
|:---|:---|:---|:---|:---|:---|:---|
| **T01** | `DRAFT` | `DRAFT` | Any (template, variables, summary) | **ALLOW** | **ALLOW** | **TESTED BOTH** |
| **T02** | `DRAFT` | `PUBLISHED` | `status='PUBLISHED'`, `published_at` set | **ALLOW** | **ALLOW** | **TESTED BOTH** |
| **T03** | `DRAFT` | `DEPRECATED` | Direct jump from draft to deprecated | **REJECT** (`ABORT`) | **REJECT** (`RAISE EXCEPTION`) | **TESTED BOTH** |
| **T04** | `PUBLISHED` | `DRAFT` | Reversion to draft | **REJECT** (`ABORT`) | **REJECT** (`RAISE EXCEPTION`) | **TESTED BOTH** |
| **T05** | `PUBLISHED` | `PUBLISHED` | In-place change to template or variables | **REJECT** (`ABORT`) | **REJECT** (`RAISE EXCEPTION`) | **TESTED BOTH** |
| **T06** | `PUBLISHED` | `PUBLISHED` | In-place change to `change_summary` | **REJECT** (`ABORT`) | **REJECT** (`RAISE EXCEPTION`) | **TESTED BOTH** |
| **T07** | `PUBLISHED` | `PUBLISHED` | In-place change to `published_at` / timestamps | **REJECT** (`ABORT`) | **REJECT** (`RAISE EXCEPTION`) | **TESTED BOTH** |
| **T08** | `PUBLISHED` | `DEPRECATED` | Only `status` changes; all other 9 cols identical | **ALLOW** | **ALLOW** | **TESTED BOTH** |
| **T09** | `PUBLISHED` | `DEPRECATED` | `status` changes AND `change_summary` modified | **REJECT** (`ABORT`) | **REJECT** (`RAISE EXCEPTION`) | **TESTED BOTH** |
| **T10** | `PUBLISHED` | `DEPRECATED` | `status` changes AND template/vars modified | **REJECT** (`ABORT`) | **REJECT** (`RAISE EXCEPTION`) | **TESTED BOTH** |
| **T11** | `DEPRECATED` | `DRAFT` | Reactivation to draft | **REJECT** (`ABORT`) | **REJECT** (`RAISE EXCEPTION`) | **TESTED BOTH** |
| **T12** | `DEPRECATED` | `PUBLISHED` | Reactivation to published | **REJECT** (`ABORT`) | **REJECT** (`RAISE EXCEPTION`) | **TESTED BOTH** |
| **T13** | `DEPRECATED` | `DEPRECATED` | In-place update of any column | **REJECT** (`ABORT`) | **REJECT** (`RAISE EXCEPTION`) | **TESTED BOTH** |
| **T14** | `DRAFT` | *(DELETED)* | `DELETE FROM prompt_versions WHERE status='DRAFT'` | **ALLOW** | **ALLOW** | **TESTED BOTH** |
| **T15** | `PUBLISHED` | *(DELETED)* | `DELETE FROM prompt_versions WHERE status='PUBLISHED'` | **REJECT** (`ABORT`) | **REJECT** (`RAISE EXCEPTION`) | **TESTED BOTH** |
| **T16** | `DEPRECATED` | *(DELETED)* | `DELETE FROM prompt_versions WHERE status='DEPRECATED'` | **REJECT** (`ABORT`) | **REJECT** (`RAISE EXCEPTION`) | **TESTED BOTH** |

---

## 3. Parent Family Cascading Deletion Matrix

Prompt versions belong to a parent `PromptFamily` record. The parent container deletion rules are enforced by specific triggers on `prompt_families`:

| ID | Family State | Child Version States | SQL Operation | SQLite Trigger Action | PostgreSQL Trigger Action | Status |
|:---|:---|:---|:---|:---|:---|:---|
| **F01** | Active | Only `DRAFT` versions exist | `DELETE FROM prompt_families` | **ALLOW** (Cascades to drafts) | **ALLOW** (Cascades to drafts) | **TESTED BOTH** |
| **F02** | Active | Contains 1+ `PUBLISHED` versions | `DELETE FROM prompt_families` | **REJECT** (`ABORT`) | **REJECT** (`RAISE EXCEPTION`) | **TESTED BOTH** |
| **F03** | Active | Contains 1+ `DEPRECATED` versions | `DELETE FROM prompt_families` | **REJECT** (`ABORT`) | **REJECT** (`RAISE EXCEPTION`) | **TESTED BOTH** |
| **F04** | Active | Mixed: `DRAFT` and `PUBLISHED` | `DELETE FROM prompt_families` | **REJECT** (`ABORT`) | **REJECT** (`RAISE EXCEPTION`) | **TESTED BOTH** |
| **F05** | Active | No versions exist (Empty family) | `DELETE FROM prompt_families` | **ALLOW** | **ALLOW** | **TESTED BOTH** |

---

## 4. Dual-Engine Implementation Details

### 4.1 SQLite Triggers (`app/db/session.py` and Alembic 002)

SQLite triggers use `SELECT RAISE(ABORT, 'error_message')` inside `BEFORE UPDATE` and `BEFORE DELETE` triggers:

```sql
-- Version Update Immutability Trigger
CREATE TRIGGER IF NOT EXISTS trg_prevent_published_prompt_version_mutation
BEFORE UPDATE ON prompt_versions
FOR EACH ROW
WHEN (
    OLD.status IN ('PUBLISHED', 'DEPRECATED')
    AND NOT (
        OLD.status = 'PUBLISHED'
        AND NEW.status = 'DEPRECATED'
        AND NEW.id = OLD.id
        AND NEW.prompt_family_id = OLD.prompt_family_id
        AND NEW.version_number = OLD.version_number
        AND NEW.prompt_fingerprint = OLD.prompt_fingerprint
        AND NEW.messages_template = OLD.messages_template
        AND NEW.variable_definitions = OLD.variable_definitions
        AND (NEW.change_summary = OLD.change_summary OR (NEW.change_summary IS NULL AND OLD.change_summary IS NULL))
        AND NEW.created_at = OLD.created_at
        AND NEW.published_at = OLD.published_at
    )
)
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Published and deprecated prompt versions are immutable. Permitted transition: PUBLISHED -> DEPRECATED without modifying any other column.');
END;

-- Version Delete Immutability Trigger
CREATE TRIGGER IF NOT EXISTS trg_prevent_published_prompt_version_deletion
BEFORE DELETE ON prompt_versions
FOR EACH ROW
WHEN (OLD.status IN ('PUBLISHED', 'DEPRECATED'))
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Cannot delete PUBLISHED or DEPRECATED prompt versions.');
END;

-- Family Cascade Delete Prevention Trigger
CREATE TRIGGER IF NOT EXISTS trg_prevent_family_deletion_with_immutable_versions
BEFORE DELETE ON prompt_families
FOR EACH ROW
WHEN (
    EXISTS (
        SELECT 1 FROM prompt_versions
        WHERE prompt_family_id = OLD.id
        AND status IN ('PUBLISHED', 'DEPRECATED')
    )
)
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Cannot delete prompt family containing PUBLISHED or DEPRECATED versions.');
END;
```

### 4.2 PostgreSQL Triggers (PL/pgSQL Functions)

PostgreSQL executes PL/pgSQL trigger procedures attached to `BEFORE UPDATE` and `BEFORE DELETE`:

```sql
CREATE OR REPLACE FUNCTION fn_prevent_prompt_version_mutation()
RETURNS TRIGGER AS $$
BEGIN
    IF OLD.status IN ('PUBLISHED', 'DEPRECATED') THEN
        IF OLD.status = 'PUBLISHED' AND NEW.status = 'DEPRECATED' THEN
            IF NEW.id = OLD.id
               AND NEW.prompt_family_id = OLD.prompt_family_id
               AND NEW.version_number = OLD.version_number
               AND NEW.prompt_fingerprint = OLD.prompt_fingerprint
               AND NEW.messages_template = OLD.messages_template
               AND NEW.variable_definitions = OLD.variable_definitions
               AND (NEW.change_summary = OLD.change_summary OR (NEW.change_summary IS NULL AND OLD.change_summary IS NULL))
               AND NEW.created_at = OLD.created_at
               AND NEW.published_at = OLD.published_at
            THEN
                RETURN NEW;
            ELSE
                RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Transition from PUBLISHED to DEPRECATED must not modify any other columns.';
            END IF;
        ELSE
            RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Published and deprecated prompt versions are immutable. Attempted transition: % -> %', OLD.status, NEW.status;
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION fn_prevent_prompt_family_deletion()
RETURNS TRIGGER AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM prompt_versions
        WHERE prompt_family_id = OLD.id
        AND status IN ('PUBLISHED', 'DEPRECATED')
    ) THEN
        RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Cannot delete prompt family (%) containing PUBLISHED or DEPRECATED versions.', OLD.id;
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;
```

---

## 5. Verification Test Matrix

The transition matrix is validated by four automated test suites:

1. `tests/test_database_triggers.py`: 7 tests covering ORM-level updates, direct deletes, cascade deletes, and draft modifications.
2. `tests/test_trigger_transition_matrix.py`: 16 comprehensive tests explicitly covering all 16 state transitions via raw SQL queries.
3. `tests/test_sqlite_independent_connection.py`: Independent zero-dependency tests using raw standard-library `sqlite3.connect` on disk files, verifying trigger behavior without SQLAlchemy or Python hooks.
4. `tests/test_postgresql_live_validation.py`: 7 live integration tests executed directly against PostgreSQL 18.3 verifying SQL rejections, transitions, concurrency, and schema constraints.

