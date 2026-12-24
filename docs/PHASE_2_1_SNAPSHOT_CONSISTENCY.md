# Phase 2.1 — Snapshot Concurrency & Point-in-Time Consistency

**Repository:** `evalforge-prompt-testing`  
**Milestone:** Phase 2.1 — Database Reliability & Isolation Engineering  
**Components:** `app.services.dataset_service`, `app.db.models.dataset.SuiteSnapshot`  
**Database Engines:** SQLite 3 (aiosqlite) & PostgreSQL 18.3 (asyncpg)

---

## 1. Concurrency Problem Space

An evaluation suite snapshot represents a permanent point-in-time baseline for regression testing. Concurrency anomalies during snapshot generation can corrupt evaluation benchmarks:
1. **Phantom Memberships:** Test cases added or removed from the suite while a snapshot query executes could result in a snapshot containing half of an in-flight modification.
2. **Case State Skew:** If test case inputs are updated while the snapshot loops over member cases, the snapshot could capture partially modified inputs.
3. **Version Race Condition:** If two independent processes or workers request snapshot creation simultaneously for the same suite, both might compute `max(version) + 1 == 1` and attempt to insert conflicting records with version 1.

---

## 2. Dual-Engine Concurrency Architecture

To guarantee point-in-time consistency and serializability across both supported engines:

### 2.1 PostgreSQL: Row-Level Locking (`FOR UPDATE`)
On PostgreSQL 15+, the snapshot transaction initiates by locking the `test_suites` row:
```sql
SELECT test_suites.id, test_suites.name, ...
FROM test_suites
WHERE test_suites.id = :suite_id
FOR UPDATE;
```

#### Behavioral Guarantees:
* Any concurrent transaction attempting to `UPDATE test_suites`, add cases via `TestSuiteCase`, delete cases, or initiate a second `create_snapshot` call for that suite is **blocked at the database row level** until the active snapshot transaction issues `COMMIT` or `ROLLBACK`.
* The second snapshot transaction unblocks only after the first commits, thereby seeing the newly committed `snapshot_version = 1`. It immediately computes `snapshot_version = 2`, avoiding version collision.
* Read-only queries not requesting locks (`SELECT` without `FOR UPDATE`) proceed unblocked under MVCC read-committed isolation.

### 2.2 SQLite: Monotonic Constraint & Serialization
SQLite does not provide granular row-level locking (`SELECT ... FOR UPDATE` is a no-op syntax in SQLite). Serializability is guaranteed through two independent layers:
1. **Database-Level Transaction Serialization:** SQLite serializes write transactions across threads and connections.
2. **Composite Unique Constraint:**
   ```sql
   CONSTRAINT uq_suite_snapshots_version UNIQUE (suite_id, snapshot_version)
   ```
   If two concurrent tasks simultaneously read `max_version` before committing, the first transaction commits successfully, while the second immediately raises `sqlalchemy.exc.IntegrityError` (`UNIQUE constraint failed: suite_snapshots.suite_id, suite_snapshots.snapshot_version`). Duplicate versions are physically impossible in the database schema.

---

## 3. Immutability Verification Under Mutation

Empirical tests in `tests/test_snapshot_concurrency.py` demonstrate:

### 3.1 Case Mutation Isolation
* **Scenario:** Test case `tc_1` has `{"param": "initial_value"}`. Snapshot 1 is frozen. `tc_1` is subsequently updated in the database to `{"param": "mutated_value"}`.
* **Result:** Snapshot 1's `snapshot_content` remains identical (`{"param": "initial_value"}`). The snapshot's cryptographic fingerprint is unaltered and passes verification.

### 3.2 Membership Addition & Removal Isolation
* **Scenario:** Suite contains `[tc_1, tc_2]`. Snapshot 1 is created. Subsequently, `tc_3` is added and `tc_1` is removed from the suite. The live suite now has `[tc_2, tc_3]`.
* **Result:** Snapshot 1 maintains `case_count = 2` and member IDs `[tc_1, tc_2]`.

### 3.3 Reordering Isolation
* **Scenario:** Suite member sequence is reordered from `[tc_1, tc_2]` to `[tc_2, tc_1]`.
* **Result:** Snapshot 1 maintains its original frozen sequence index. Subsequent snapshots frozen after the reorder capture the new sequence and produce a distinct content fingerprint.

