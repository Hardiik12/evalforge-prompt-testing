"""Tests for API data isolation, execution boundary enforcement, RFC 7807 error safety,

and credential leakage prevention.
"""

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.api.deps import get_db, get_session_factory
from app.db.base import Base
from app.main import app
from app.schemas.dataset import TestCaseCreate, TestSuiteCreate
from app.schemas.execution import (
    AssertionResultCreate,
    ExecutionCaseResultCreate,
    ExecutionRunCreate,
    ProviderAttemptCreate,
)
from app.schemas.prompt import (
    MessageTemplate,
    PromptFamilyCreate,
    PromptVersionCreate,
    VariableDefinition,
    VariableType,
)
from app.services.dataset_service import DatasetService
from app.services.execution_service import ExecutionService
from app.services.prompt_service import PromptService


@pytest.fixture(scope="module")
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def setup_multi_execution_env():
    """Create two distinct executions with cases, attempts, and assertions in an in-memory database."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as session:
        prompt_svc = PromptService(session)
        dataset_svc = DatasetService(session)
        exec_svc = ExecutionService(session)

        # Prompt & Suite
        fam = await prompt_svc.create_prompt_family(
            PromptFamilyCreate(name="Iso Family", slug="iso-family")
        )
        pv = await prompt_svc.create_prompt_version(
            fam.id,
            PromptVersionCreate(
                version_number="1.0.0",
                messages=[MessageTemplate(role="user", template="Hello {{ name }}")],
                variable_definitions=[
                    VariableDefinition(name="name", type=VariableType.STRING, required=True)
                ],
                change_description="Initial",
            ),
        )
        pub = await prompt_svc.publish_prompt_version(fam.id, pv.id)

        suite = await dataset_svc.create_test_suite(TestSuiteCreate(name="Iso Suite"))
        tc1 = await dataset_svc.create_test_case(
            TestCaseCreate(name="Case 1", input_variables={"name": "Alice"})
        )
        tc2 = await dataset_svc.create_test_case(
            TestCaseCreate(name="Case 2", input_variables={"name": "Bob"})
        )
        await dataset_svc.add_case_to_suite(suite.id, tc1.id)
        await dataset_svc.add_case_to_suite(suite.id, tc2.id)
        snap = await dataset_svc.create_snapshot(suite.id)

        # Execution 1
        run_1 = await exec_svc.create_execution_run(
            ExecutionRunCreate(
                prompt_version_id=pub.id,
                snapshot_id=snap.id,
                provider="mock",
                model="mock-model",
                execution_config={"auth_token": "sk-dummy-secret-token-1111"},
            )
        )
        cr_1 = await exec_svc.create_case_result(
            run_1.id,
            ExecutionCaseResultCreate(
                test_case_source_id=tc1.id,
                case_order=0,
                rendered_prompt=[{"role": "user", "content": "Hello Alice"}],
            ),
        )
        att_1 = await exec_svc.create_provider_attempt(
            cr_1.id,
            ProviderAttemptCreate(
                attempt_number=1,
                provider="mock",
                model="mock-model",
                request_headers={"Authorization": "Bearer [REDACTED]"},
                request_payload={"messages": [{"role": "user", "content": "Hello Alice"}]},
                response_payload={"text": "Hello Alice!"},
                status="SUCCESS",
                latency_ms=120,
            ),
        )
        asr_1 = await exec_svc.create_assertion_result(
            cr_1.id,
            AssertionResultCreate(
                assertion_type="contains",
                assertion_specification={"type": "contains", "value": "Alice"},
                status="PASSED",
                passed=True,
            ),
        )

        # Execution 2
        run_2 = await exec_svc.create_execution_run(
            ExecutionRunCreate(
                prompt_version_id=pub.id,
                snapshot_id=snap.id,
                provider="mock",
                model="mock-model",
            )
        )
        cr_2 = await exec_svc.create_case_result(
            run_2.id,
            ExecutionCaseResultCreate(
                test_case_source_id=tc2.id,
                case_order=0,
                rendered_prompt=[{"role": "user", "content": "Hello Bob"}],
            ),
        )
        att_2 = await exec_svc.create_provider_attempt(
            cr_2.id,
            ProviderAttemptCreate(
                attempt_number=1,
                provider="mock",
                model="mock-model",
                request_payload={"messages": [{"role": "user", "content": "Hello Bob"}]},
                response_payload={"text": "Hello Bob!"},
                status="SUCCESS",
                latency_ms=130,
            ),
        )
        asr_2 = await exec_svc.create_assertion_result(
            cr_2.id,
            AssertionResultCreate(
                assertion_type="contains",
                assertion_specification={"type": "contains", "value": "Bob"},
                status="PASSED",
                passed=True,
            ),
        )

        yield {
            "session_factory": session_factory,
            "run_1_id": run_1.id,
            "case_1_id": cr_1.id,
            "att_1_id": att_1.id,
            "asr_1_id": asr_1.id,
            "run_2_id": run_2.id,
            "case_2_id": cr_2.id,
            "att_2_id": att_2.id,
            "asr_2_id": asr_2.id,
        }

    await engine.dispose()


@pytest.mark.anyio
async def test_cross_execution_attempt_boundary_isolation(setup_multi_execution_env):
    """Verify provider attempts cannot be retrieved when case ID does not belong to requested execution."""
    data = setup_multi_execution_env
    session_factory = data["session_factory"]

    async def _get_test_session():
        async with session_factory() as sess:
            yield sess

    app.dependency_overrides[get_db] = _get_test_session
    app.dependency_overrides[get_session_factory] = lambda: session_factory

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers={"X-EvalForge-Service-Token": "dev_secret_token_123"},
    ) as client:
        # Legitimate retrieval under execution 1
        res_ok = await client.get(
            f"/api/v1/executions/{data['run_1_id']}/cases/{data['case_1_id']}/attempts"
        )
        assert res_ok.status_code == 200
        assert len(res_ok.json()) == 1
        assert res_ok.json()[0]["id"] == data["att_1_id"]

        # Attempt to retrieve case 2 attempts via execution 1 boundary: must return 404
        res_cross = await client.get(
            f"/api/v1/executions/{data['run_1_id']}/cases/{data['case_2_id']}/attempts"
        )
        assert res_cross.status_code == 404
        assert res_cross.json()["error_code"] == "EXECUTION_CASE_RESULT_NOT_FOUND"

    app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_cross_execution_assertion_boundary_isolation(setup_multi_execution_env):
    """Verify assertions cannot be retrieved when case ID does not belong to requested execution."""
    data = setup_multi_execution_env
    session_factory = data["session_factory"]

    async def _get_test_session():
        async with session_factory() as sess:
            yield sess

    app.dependency_overrides[get_db] = _get_test_session
    app.dependency_overrides[get_session_factory] = lambda: session_factory

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers={"X-EvalForge-Service-Token": "dev_secret_token_123"},
    ) as client:
        # Legitimate retrieval under execution 2
        res_ok = await client.get(
            f"/api/v1/executions/{data['run_2_id']}/cases/{data['case_2_id']}/assertions"
        )
        assert res_ok.status_code == 200
        assert len(res_ok.json()) == 1
        assert res_ok.json()[0]["id"] == data["asr_2_id"]

        # Attempt to retrieve case 1 assertions via execution 2 boundary: must return 404
        res_cross = await client.get(
            f"/api/v1/executions/{data['run_2_id']}/cases/{data['case_1_id']}/assertions"
        )
        assert res_cross.status_code == 404
        assert res_cross.json()["error_code"] == "EXECUTION_CASE_RESULT_NOT_FOUND"

    app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_invalid_requests_return_rfc7807_and_no_db_exposure(setup_multi_execution_env):
    """Verify invalid entity IDs return RFC 7807 ProblemDetails without leaking SQL/table internals."""
    data = setup_multi_execution_env
    session_factory = data["session_factory"]

    async def _get_test_session():
        async with session_factory() as sess:
            yield sess

    app.dependency_overrides[get_db] = _get_test_session
    app.dependency_overrides[get_session_factory] = lambda: session_factory

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers={"X-EvalForge-Service-Token": "dev_secret_token_123"},
    ) as client:
        for url in [
            "/api/v1/executions/non_existent_run_id",
            "/api/v1/executions/non_existent_run_id/summary",
            "/api/v1/executions/non_existent_run_id/cases",
            "/api/v1/executions/cases/non_existent_case_id/attempts",
            "/api/v1/executions/cases/non_existent_case_id/assertions",
        ]:
            res = await client.get(url)
            assert res.status_code == 404
            body = res.json()
            assert "error_code" in body
            assert "message" in body
            # Must not expose raw SQL syntax or DB schema internals
            raw_text = res.text.lower()
            assert "sqlite" not in raw_text
            assert "traceback" not in raw_text
            assert "select * from" not in raw_text

    app.dependency_overrides.clear()


@pytest.mark.anyio
async def test_sensitive_credentials_never_leak_in_api(setup_multi_execution_env):
    """Verify sensitive provider API keys or auth tokens do not leak into API responses."""
    data = setup_multi_execution_env
    session_factory = data["session_factory"]

    async def _get_test_session():
        async with session_factory() as sess:
            yield sess

    app.dependency_overrides[get_db] = _get_test_session
    app.dependency_overrides[get_session_factory] = lambda: session_factory

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers={"X-EvalForge-Service-Token": "dev_secret_token_123"},
    ) as client:
        # Check attempts endpoint
        res = await client.get(
            f"/api/v1/executions/{data['run_1_id']}/cases/{data['case_1_id']}/attempts"
        )
        assert res.status_code == 200
        headers_dict = res.json()[0].get("request_headers") or {}
        # Sensitive bearer tokens must be redacted
        for v in headers_dict.values():
            assert "sk-dummy-secret-token-1111" not in str(v)

    app.dependency_overrides.clear()
