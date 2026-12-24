"""In-process background task coordinator for execution runs.

Note on Durability:
Execution background processing in Project 04 is an in-process, non-durable concurrency manager.
Execution tasks are scheduled on the local asyncio event loop via asyncio.create_task.
Tasks in flight during process termination or sudden crashes are not persisted in external message brokers
(such as Celery, Redis, or SQS) and will remain in their last committed database status.
"""

import asyncio
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import logger
from app.schemas.execution import ExecutionRunTransitionRequest
from app.services.execution_runner_service import ExecutionRunnerService
from app.services.execution_service import ExecutionService
from app.services.provider_service import ProviderAdapterFactory


class ExecutionTaskManager:
    """Coordinates in-process background execution runs, tracks tasks, and supports cooperative cancellation."""

    def __init__(self, provider_factory: ProviderAdapterFactory | None = None) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._provider_factory = provider_factory

    @property
    def active_task_count(self) -> int:
        """Return the number of currently active in-process background tasks."""
        return len(self._tasks)

    def is_running(self, run_id: str) -> bool:
        """Check if an execution run is currently being processed by an in-flight background task."""
        return run_id in self._cancel_events

    def dispatch_execution(
        self,
        run_id: str,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> asyncio.Task[Any]:
        """Dispatch ExecutionRunnerService.execute_run in the background."""
        cancel_event = asyncio.Event()
        self._cancel_events[run_id] = cancel_event

        task = asyncio.create_task(
            self._run_wrapper(run_id, cancel_event, session_factory),
            name=f"exec-run-{run_id}",
        )
        self._tasks.add(task)

        def _cleanup(t: asyncio.Task[Any]) -> None:
            self._tasks.discard(t)
            self._cancel_events.pop(run_id, None)
            if not t.cancelled():
                exc = t.exception()
                if exc:
                    logger.error(
                        f"Background execution run '{run_id}' encountered unexpected error: {exc}",
                        exc_info=exc,
                    )

        task.add_done_callback(_cleanup)
        return task

    async def _run_wrapper(
        self,
        run_id: str,
        cancel_event: asyncio.Event,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        """Execute runner within an isolated database session and record terminal interruption states."""
        try:
            async with session_factory() as session:
                runner = ExecutionRunnerService(session, provider_factory=self._provider_factory)
                await runner.execute_run(run_id, cancellation_token=cancel_event)
        except asyncio.CancelledError:
            logger.warning(
                f"Execution run '{run_id}' background worker received CancelledError (interrupted/shutdown)."
            )
            try:
                async with session_factory() as session:
                    svc = ExecutionService(session)
                    run = await svc.get_execution_run(run_id)
                    if run and run.status in ("QUEUED", "RUNNING"):
                        await svc.transition_execution_status(
                            run_id,
                            ExecutionRunTransitionRequest(
                                target_status="CANCELLED",
                                failure_code="WORKER_SHUTDOWN",
                                failure_summary="Execution was interrupted by application shutdown or worker cancellation.",
                            ),
                        )
            except Exception as persist_ex:
                logger.error(
                    f"Failed to record WORKER_SHUTDOWN status for execution '{run_id}': {persist_ex}"
                )
            raise
        except Exception as e:
            logger.error(
                f"Execution run '{run_id}' failed in background worker: {e}",
                exc_info=True,
            )
            try:
                async with session_factory() as session:
                    svc = ExecutionService(session)
                    run = await svc.get_execution_run(run_id)
                    if run and run.status in ("QUEUED", "RUNNING"):
                        await svc.transition_execution_status(
                            run_id,
                            ExecutionRunTransitionRequest(
                                target_status="FAILED",
                                failure_code="WORKER_ERROR",
                                failure_summary=f"Worker exception: {str(e)[:300]}",
                            ),
                        )
            except Exception as persist_ex:
                logger.error(
                    f"Failed to record WORKER_ERROR status for execution '{run_id}': {persist_ex}"
                )

    def request_cancellation(self, run_id: str) -> bool:
        """Request cooperative cancellation for an in-flight background execution."""
        event = self._cancel_events.get(run_id)
        if event is not None:
            event.set()
            return True
        return False

    async def shutdown(self, timeout_seconds: float = 10.0) -> None:
        """Gracefully signal and await completion of in-flight tasks during application shutdown."""
        logger.info(
            f"Shutting down ExecutionTaskManager with {len(self._tasks)} active background tasks..."
        )
        for event in self._cancel_events.values():
            event.set()

        for t in list(self._tasks):
            t.cancel()

        if self._tasks:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*list(self._tasks), return_exceptions=True),
                    timeout=timeout_seconds,
                )
            except TimeoutError:
                logger.warning(
                    f"ExecutionTaskManager shutdown timed out after {timeout_seconds}s with {len(self._tasks)} tasks still active."
                )

        self._tasks.clear()
        self._cancel_events.clear()


default_task_manager = ExecutionTaskManager()
