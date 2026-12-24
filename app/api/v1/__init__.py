"""API v1 router."""

from fastapi import APIRouter, Depends

from app.api.deps import verify_service_token
from app.api.v1.datasets import router as datasets_router
from app.api.v1.executions import router as executions_router
from app.api.v1.health import router as health_router
from app.api.v1.prompts import router as prompts_router

api_router = APIRouter()

# Health (Public Infrastructure Probes)
api_router.include_router(health_router, prefix="")

# Protected Business Routes (Service Token Required)
protected_deps = [Depends(verify_service_token)]

# Prompt routes under both /prompt-families and /prompts for compatibility
api_router.include_router(prompts_router, prefix="/prompt-families", dependencies=protected_deps)
api_router.include_router(prompts_router, prefix="/prompts", dependencies=protected_deps)

# Datasets, Test Cases, Suites, Snapshots
api_router.include_router(datasets_router, prefix="", dependencies=protected_deps)

# Execution runs, case results, attempts, assertions, events
api_router.include_router(executions_router, prefix="", dependencies=protected_deps)
