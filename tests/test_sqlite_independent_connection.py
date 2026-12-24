"""Verification of SQLite triggers using independent, raw sqlite3 connections."""

import os
import sqlite3

import pytest

from app.db.session import SQLITE_TRIGGERS


@pytest.fixture
def independent_sqlite_db():
    """Create an on-disk SQLite database with full schema and triggers for raw connection testing."""
    db_path = "/tmp/evalforge_independent_audit.db"
    if os.path.exists(db_path):
        os.remove(db_path)

    # Setup database with raw sqlite3
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("""
    CREATE TABLE prompt_families (
        id VARCHAR(36) PRIMARY KEY,
        slug VARCHAR(128) NOT NULL UNIQUE,
        name VARCHAR(255) NOT NULL,
        description TEXT,
        tags JSON NOT NULL DEFAULT '[]',
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """)
    conn.execute("""
    CREATE TABLE prompt_versions (
        id VARCHAR(36) PRIMARY KEY,
        prompt_family_id VARCHAR(36) NOT NULL REFERENCES prompt_families(id) ON DELETE CASCADE,
        version_number VARCHAR(32) NOT NULL,
        status VARCHAR(16) NOT NULL DEFAULT 'DRAFT',
        prompt_fingerprint VARCHAR(96) NOT NULL,
        messages_template JSON NOT NULL,
        variable_definitions JSON NOT NULL,
        change_summary TEXT,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        published_at DATETIME,
        CONSTRAINT uq_family_version UNIQUE (prompt_family_id, version_number)
    );
    """)
    conn.execute("""
    CREATE TABLE test_cases (
        id VARCHAR(36) PRIMARY KEY,
        name VARCHAR(255) NOT NULL,
        description TEXT,
        input_variables JSON NOT NULL DEFAULT '{}',
        expected_outcomes JSON NOT NULL DEFAULT '{}',
        tags JSON NOT NULL DEFAULT '[]',
        category VARCHAR(100),
        metadata JSON NOT NULL DEFAULT '{}',
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """)
    conn.execute("""
    CREATE TABLE test_suites (
        id VARCHAR(36) PRIMARY KEY,
        name VARCHAR(255) NOT NULL,
        description TEXT,
        tags JSON NOT NULL DEFAULT '[]',
        prompt_family_id VARCHAR(36) REFERENCES prompt_families(id) ON DELETE SET NULL,
        prompt_version_id VARCHAR(36) REFERENCES prompt_versions(id) ON DELETE SET NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """)
    conn.execute("""
    CREATE TABLE test_suite_cases (
        id VARCHAR(36) PRIMARY KEY,
        suite_id VARCHAR(36) NOT NULL REFERENCES test_suites(id) ON DELETE CASCADE,
        case_id VARCHAR(36) NOT NULL REFERENCES test_cases(id) ON DELETE CASCADE,
        order_index INTEGER NOT NULL DEFAULT 0,
        added_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (suite_id, case_id)
    );
    """)
    conn.execute("""
    CREATE TABLE suite_snapshots (
        id VARCHAR(36) PRIMARY KEY,
        suite_id VARCHAR(36) NOT NULL REFERENCES test_suites(id) ON DELETE RESTRICT,
        snapshot_version INTEGER NOT NULL,
        snapshot_fingerprint VARCHAR(80) NOT NULL,
        snapshot_content JSON NOT NULL,
        case_count INTEGER NOT NULL,
        provenance_metadata JSON NOT NULL DEFAULT '{}',
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (suite_id, snapshot_version)
    );
    """)
    conn.execute("""
    CREATE TABLE execution_runs (
        id VARCHAR(36) PRIMARY KEY,
        parent_execution_id VARCHAR(36) REFERENCES execution_runs(id) ON DELETE SET NULL,
        prompt_family_id VARCHAR(36) NOT NULL REFERENCES prompt_families(id) ON DELETE RESTRICT,
        prompt_version_id VARCHAR(36) NOT NULL REFERENCES prompt_versions(id) ON DELETE RESTRICT,
        prompt_fingerprint VARCHAR(96) NOT NULL,
        prompt_fingerprint_version VARCHAR(20) NOT NULL DEFAULT 'PROMPT_V2',
        suite_id VARCHAR(36) NOT NULL,
        snapshot_id VARCHAR(36) NOT NULL REFERENCES suite_snapshots(id) ON DELETE RESTRICT,
        dataset_fingerprint VARCHAR(80) NOT NULL,
        dataset_fingerprint_version VARCHAR(20) NOT NULL DEFAULT 'DATASET_V2',
        execution_fingerprint VARCHAR(80) NOT NULL,
        provider VARCHAR(50) NOT NULL,
        model VARCHAR(100) NOT NULL,
        execution_config JSON NOT NULL DEFAULT '{}',
        assertion_config JSON NOT NULL DEFAULT '{}',
        status VARCHAR(30) NOT NULL DEFAULT 'QUEUED',
        max_budget_usd NUMERIC(10, 6),
        reserved_budget_usd NUMERIC(10, 6) NOT NULL DEFAULT 0.0,
        actual_cost_usd NUMERIC(10, 6) NOT NULL DEFAULT 0.0,
        total_input_tokens INTEGER NOT NULL DEFAULT 0,
        total_output_tokens INTEGER NOT NULL DEFAULT 0,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        started_at DATETIME,
        completed_at DATETIME,
        cancellation_requested_at DATETIME,
        failure_code VARCHAR(50),
        failure_summary TEXT
    );
    """)
    # Install triggers
    for trigger_sql in SQLITE_TRIGGERS:
        conn.execute(trigger_sql.strip())
    conn.commit()
    conn.close()

    yield db_path

    if os.path.exists(db_path):
        os.remove(db_path)


def test_independent_connection_raw_sql_rejection(independent_sqlite_db):
    """Verify that a completely new, unconfigured sqlite3 connection enforces triggers."""
    conn = sqlite3.connect(independent_sqlite_db)
    conn.execute("PRAGMA foreign_keys = ON;")

    # 1. Insert seed data
    conn.execute(
        "INSERT INTO prompt_families (id, slug, name) VALUES ('pmt_indep', 'indep-slug', 'Indep Family')"
    )
    conn.execute(
        "INSERT INTO prompt_versions (id, prompt_family_id, version_number, status, prompt_fingerprint, messages_template, variable_definitions, created_at, published_at) "
        "VALUES ('ver_indep', 'pmt_indep', '1.0.0', 'PUBLISHED', 'fp_indep', '[]', '[]', '2026-01-01', '2026-01-02')"
    )
    conn.commit()

    # 2. Open a SECOND independent connection
    conn2 = sqlite3.connect(independent_sqlite_db)

    # 3. Raw SQL UPDATE from second connection must fail
    with pytest.raises(sqlite3.IntegrityError) as exc_info:
        conn2.execute(
            "UPDATE prompt_versions SET messages_template = '[{\"tampered\": true}]' WHERE id = 'ver_indep'"
        )
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)

    # 4. Raw SQL DELETE from second connection must fail
    with pytest.raises(sqlite3.IntegrityError) as exc_info:
        conn2.execute("DELETE FROM prompt_versions WHERE id = 'ver_indep'")
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)

    # 5. Raw SQL cascade delete on parent must fail
    conn2.execute("PRAGMA foreign_keys = ON;")
    with pytest.raises(sqlite3.IntegrityError) as exc_info:
        conn2.execute("DELETE FROM prompt_families WHERE id = 'pmt_indep'")
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)

    # 6. Verify data integrity after failed attempts
    row = conn2.execute(
        "SELECT status, messages_template FROM prompt_versions WHERE id = 'ver_indep'"
    ).fetchone()
    assert row[0] == "PUBLISHED"
    assert row[1] == "[]"

    conn.close()
    conn2.close()


def test_independent_connection_snapshot_immutability(independent_sqlite_db):
    """Verify that raw SQL UPDATE and DELETE on suite_snapshots are blocked on independent SQLite connections."""
    conn = sqlite3.connect(independent_sqlite_db)
    conn.execute("PRAGMA foreign_keys = ON;")

    # 1. Insert seed suite and snapshot
    conn.execute("INSERT INTO test_suites (id, name) VALUES ('ts_indep', 'Indep Suite')")
    conn.execute(
        "INSERT INTO suite_snapshots (id, suite_id, snapshot_version, snapshot_fingerprint, snapshot_content, case_count) "
        "VALUES ('snp_indep', 'ts_indep', 1, 'DATASET_V1:dummy', '{\"cases\":[]}', 0)"
    )
    conn.commit()

    # 2. Open a second independent connection
    conn2 = sqlite3.connect(independent_sqlite_db)

    # 3. Direct SQL UPDATE on snapshot must fail
    with pytest.raises(sqlite3.IntegrityError) as exc_info:
        conn2.execute(
            "UPDATE suite_snapshots SET snapshot_fingerprint = 'tampered' WHERE id = 'snp_indep'"
        )
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)

    # 4. Direct SQL DELETE on snapshot must fail
    with pytest.raises(sqlite3.IntegrityError) as exc_info:
        conn2.execute("DELETE FROM suite_snapshots WHERE id = 'snp_indep'")
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)

    # 5. Direct SQL DELETE on test_suite with snapshot must fail
    conn2.execute("PRAGMA foreign_keys = ON;")
    with pytest.raises(sqlite3.IntegrityError) as exc_info:
        conn2.execute("DELETE FROM test_suites WHERE id = 'ts_indep'")
    assert "IMMUTABILITY_VIOLATION" in str(exc_info.value)

    conn.close()
    conn2.close()
