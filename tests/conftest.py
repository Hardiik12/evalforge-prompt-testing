"""Shared pytest fixtures for evalforge-prompt-testing."""

from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.api.deps import get_db
from app.main import app
from app.schemas.prompt import (
    MessageRole,
    MessageTemplate,
    PromptFamilyCreate,
    PromptVersionCreate,
    VariableDefinition,
    VariableType,
)
from app.services.prompt_service import PromptService


@pytest.fixture
def anyio_backend():
    """Ensure AnyIO uses asyncio backend for async tests."""
    return "asyncio"


@pytest.fixture
async def test_engine() -> AsyncGenerator[AsyncEngine, None]:
    """Provide an isolated, in-memory SQLite async engine with foreign keys enabled."""
    from sqlalchemy import event

    from app.db.session import init_db

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine.sync_engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    await init_db(target_engine=engine)
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(test_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    """Provide an isolated database session per test."""
    session_factory = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    async with session_factory() as session:
        yield session


@pytest.fixture
async def prompt_service(db_session: AsyncSession) -> PromptService:
    """Provide a configured PromptService."""
    return PromptService(session=db_session)


@pytest.fixture
async def async_client(test_engine: AsyncEngine) -> AsyncGenerator[AsyncClient, None]:
    """Provide an AsyncClient wired to the test database session."""
    session_factory = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers={"X-EvalForge-Service-Token": "dev_secret_token_123"},
    ) as client:
        yield client

    app.dependency_overrides.clear()


@pytest.fixture
def sample_family_payload() -> PromptFamilyCreate:
    """Return a standard prompt family creation payload."""
    return PromptFamilyCreate(
        slug="customer-support-triage",
        name="Customer Support Intent Triage",
        description="Classifies customer inquiries into billing, technical, or refund categories.",
        tags=["support", "intent", "classification"],
    )


@pytest.fixture
def sample_version_payload() -> PromptVersionCreate:
    """Return a standard prompt version creation payload with multi-role messages and typed variables."""
    return PromptVersionCreate(
        version_number="1.0.0",
        change_summary="Initial triage prompt with JSON schema output requirements.",
        messages=[
            MessageTemplate(
                role=MessageRole.SYSTEM,
                template="You are a customer support triage assistant for Acme Corp. Categorize into: BILLING, TECH, or REFUND.",
            ),
            MessageTemplate(
                role=MessageRole.USER,
                template="Query: {{ customer_query }}\nTier: {{ customer_tier }}\nRetries: {{ retry_count }}\nEscalate: {{ is_urgent }}",
            ),
        ],
        variable_definitions=[
            VariableDefinition(
                name="customer_query",
                type=VariableType.STRING,
                is_required=True,
                description="Verbatim text from customer",
            ),
            VariableDefinition(
                name="customer_tier",
                type=VariableType.STRING,
                is_required=False,
                default="standard",
                description="Membership tier",
            ),
            VariableDefinition(
                name="retry_count",
                type=VariableType.NUMBER,
                is_required=False,
                default=0,
                description="Previous attempt count",
            ),
            VariableDefinition(
                name="is_urgent",
                type=VariableType.BOOLEAN,
                is_required=False,
                default=False,
                description="Priority flag",
            ),
        ],
    )
