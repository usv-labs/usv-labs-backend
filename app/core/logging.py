import logging

import structlog

from app.core.enums import Environment
from app.core.settings import settings


def configure_logging() -> None:
    logging.basicConfig(format="%(message)s", level=settings.LOG_LEVEL)

    renderer = (
        structlog.dev.ConsoleRenderer()
        if settings.ENVIRONMENT == Environment.DEVELOPMENT
        else structlog.processors.JSONRenderer()
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            renderer,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
    )


logger = structlog.get_logger()
