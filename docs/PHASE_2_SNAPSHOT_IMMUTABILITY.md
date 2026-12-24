# EvalForge Project 04 — Phase 2: Snapshot Immutability Architecture

**Repository:** `evalforge-prompt-testing`  
**Milestone:** Phase 2 — Test Case Registry & Immutable Dataset Snapshots  
**Date:** November 2026  
**Status:** Approved & Enforced  

---

## 1. Executive Summary

In evaluation benchmarks, historical auditability requires that a published dataset snapshot is permanently frozen. If test cases could be retroactively edited, historic evaluation runs would become unrepeatable and scientifically unverifiable.

Phase 2 enforces dataset immutability across three defensive boundaries:
1. **Content Isolation:** Snapshots store a complete frozen copy of all member test cases and variable values at creation time. Subsequent updates or deletions of the source `TestCase` records do not affect existing snapshots.
2. **Application & ORM Layer:** SQLAlchemy ORM hooks reject `session.flush()` updates or deletes on `SuiteSnapshot`.
3. **Database Engine Triggers:** Native triggers in both SQLite and PostgreSQL reject direct raw SQL `UPDATE` and `DELETE` statements on `suite_snapshots`, and prevent deleting any parent `test_suites` containing snapshots.

---

## 2. Multi-Layer Defense Architecture

```mermaid
flowchart TD
    Client[Client / SQL Query / API] --> Check{Operation Target}
    
    Check -->|TestCase / TestSuite Draft| Allowed[Allowed Mutation]
    
    Check -->|SuiteSnapshot UPDATE| Layer1[Layer 1: ORM before_update Hook]
    Check -->|SuiteSnapshot DELETE| Layer1Del[Layer 1: ORM before_delete Hook]
    Check -->|Direct Raw SQL on Snapshot| Layer2[Layer 2: Database Engine Trigger]
    
    Layer1 -->|Intercepts in Session| Rejection[SuiteImmutabilityViolationError]
    Layer1Del -->|Intercepts in Session| Rejection
    Layer2 -->|Intercepts at DB Engine| Abort[IMMUTABILITY_VIOLATION Engine Abort]
```

### 2.1 Content Isolation & Permanence
When `create_snapshot(suite_id)` executes:
1. It queries the suite and all ordered `TestSuiteCase` memberships.
2. It constructs a deep-copied, frozen JSON dictionary (`snapshot_content`) containing:
   - Case names, descriptions, and categories.
   - Exact input variable key-value pairs.
   - Exact expected outcomes and assertions.
   - Tags and authoring metadata.
   - Original sequence index.
3. It computes the cryptographic `DATASET_V1:` fingerprint.
4. It persists `SuiteSnapshot` transactionally.

*Subsequent Mutation Independence:* If an engineer updates a test case's `input_variables` from `{"n": 1}` to `{"n": 999}`, or deletes the test case entirely, the snapshot's `snapshot_content` remains bit-for-bit unchanged. Cryptographic verification via `verify_snapshot_fingerprint(snapshot_id)` continues to pass.

---

## 3. Database Engine Trigger Implementation

### 3.1 SQLite Triggers (`app/db/session.py` & Alembic 003)

```sql
-- Prevent updates on suite_snapshots
CREATE TRIGGER IF NOT EXISTS trg_prevent_suite_snapshot_update
BEFORE UPDATE ON suite_snapshots
FOR EACH ROW
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Suite snapshots are permanently immutable and cannot be updated.');
END;

-- Prevent deletes on suite_snapshots
CREATE TRIGGER IF NOT EXISTS trg_prevent_suite_snapshot_delete
BEFORE DELETE ON suite_snapshots
FOR EACH ROW
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Suite snapshots are permanently immutable and cannot be deleted.');
END;

-- Prevent deleting parent test_suites containing snapshots
CREATE TRIGGER IF NOT EXISTS trg_prevent_test_suite_delete_with_snapshots
BEFORE DELETE ON test_suites
FOR EACH ROW
WHEN (EXISTS (SELECT 1 FROM suite_snapshots WHERE suite_id = OLD.id))
BEGIN
    SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: Cannot delete test suite containing immutable snapshots.');
END;
```

### 3.2 PostgreSQL Triggers (PL/pgSQL Functions)

```sql
-- Function to abort updates on suite_snapshots
CREATE OR REPLACE FUNCTION fn_prevent_suite_snapshot_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Suite snapshots are permanently immutable and cannot be updated.';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_suite_snapshots_immutable_update
BEFORE UPDATE ON suite_snapshots
FOR EACH ROW
EXECUTE FUNCTION fn_prevent_suite_snapshot_mutation();

-- Function to abort deletes on suite_snapshots
CREATE OR REPLACE FUNCTION fn_prevent_suite_snapshot_deletion()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Suite snapshots are permanently immutable and cannot be deleted.';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_suite_snapshots_immutable_delete
BEFORE DELETE ON suite_snapshots
FOR EACH ROW
EXECUTE FUNCTION fn_prevent_suite_snapshot_deletion();

-- Function to abort parent suite deletion when snapshots exist
CREATE OR REPLACE FUNCTION fn_prevent_test_suite_deletion_with_snapshots()
RETURNS TRIGGER AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM suite_snapshots
        WHERE suite_id = OLD.id
    ) THEN
        RAISE EXCEPTION 'IMMUTABILITY_VIOLATION: Cannot delete test suite (%) containing immutable snapshots.', OLD.id;
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_test_suites_immutable_delete
BEFORE DELETE ON test_suites
FOR EACH ROW
EXECUTE FUNCTION fn_prevent_test_suite_deletion_with_snapshots();
```

---

## 4. Verification Evidence

1. **Case Mutation Invariance:**
   - Test: `test_snapshot_creation_and_permanence_on_case_edit` in `tests/test_snapshot_creation_and_immutability.py`.
   - Verified that updating a test case in the database leaves historic snapshots unchanged.
2. **SQLite Direct SQL Rejection:**
   - Test: `test_raw_sql_update_rejected_by_trigger` and `test_raw_sql_delete_rejected_by_trigger`.
   - Verified that raw SQL `UPDATE` and `DELETE` queries raise `sqlite3.IntegrityError: IMMUTABILITY_VIOLATION`.
3. **Independent SQLite Connection Rejection:**
   - Test: `test_independent_connection_snapshot_immutability` in `tests/test_sqlite_independent_connection.py`.
   - Verified that raw standard-library connections with zero SQLAlchemy involvement enforce triggers.
4. **Live PostgreSQL 18.3 Rejection:**
   - Test: `test_pg_snapshot_raw_sql_update_rejection` and `test_pg_snapshot_raw_sql_delete_rejection` in `tests/test_dataset_postgresql_live.py`.
   - Verified that PostgreSQL engine raises `RAISE EXCEPTION: IMMUTABILITY_VIOLATION`.

