"""Logging configuration for evalforge-prompt-testing."""

import logging
import sys

from app.core.config import settings


def setup_logging() -> None:
    """Configure structured logging for the application."""
    log_format = (
        "%(asctime)s [%(levelname)s] [%(name)s] [corr=%(correlation_id)s] %(message)s"
        if hasattr(logging, "LogRecord")
        else "%(asctime)s [%(levelname)s] [%(name)s] %(message)s"
    )

    class ContextFilter(logging.Filter):
        def filter(self, record: logging.LogRecord) -> bool:
            if not hasattr(record, "correlation_id"):
                record.correlation_id = "-"
            return True

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter(log_format))
    handler.addFilter(ContextFilter())

    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
    root_logger.handlers = [handler]


logger = logging.getLogger("evalforge.prompts")
