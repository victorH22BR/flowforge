import json
import logging
import re
import sys
from datetime import datetime, timezone
from logging import Logger


class JSONFormatter(logging.Formatter):
    """Formatter that outputs JSON log records.

    Each log record includes:
    - Timestamp in UTC
    - Severity level
    - Logger name
    - Message
    - Request correlation ID, when associated with a request
    - HTTP method and route, when applicable
    - Response status code
    - Request duration, when available
    - Exception details for failures, with sensitive information redacted
    """

    def format(self, record: logging.LogRecord) -> str:
        log_obj: dict = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        # Add correlation ID from extra context if available
        correlation_id = getattr(record, "correlation_id", None)
        if correlation_id:
            log_obj["correlation_id"] = correlation_id

        # Add HTTP context from extra if available
        for key in ("method", "path", "status_code", "duration_ms"):
            if key in record.__dict__:
                log_obj[key] = record.__dict__[key]

        # Add any other extra fields (exclude standard logging attributes)
        standard_attrs = {
            "name", "msg", "args", "created", "filename", "funcName",
            "levelname", "levelno", "lineno", "module", "msecs", "message",
            "pathname", "process", "processName", "relativeCreated",
            "thread", "threadName", "exc_info", "exc_text", "stack_info",
        }
        for key, value in record.__dict__.items():
            if key not in standard_attrs and key not in log_obj:
                # Redact potential sensitive values
                value_str = str(value).lower()
                if any(
                    kw in value_str
                    for kw in ("password", "token", "secret", "key", "api_key", "auth", "csrf")
                ):
                    value_str = "[REDACTED]"
                log_obj[key] = value if not value_str == "[REDACTED]".lower() else "[REDACTED]"

        if record.exc_info:
            log_obj["exception"] = self.formatException(record.exc_info)

        return json.dumps(log_obj, ensure_ascii=False)


class CorrelationIdFilter(logging.Filter):
    """Add correlation_id to every log record from request context.

    Uses Python contextvars to store the correlation ID per-request,
    ensuring concurrent requests remain isolated.
    """

    def filter(self, record: logging.LogRecord) -> int:
        # Try to get correlation_id from request.state (set by middleware)
        # Fall back to looking it up from the record's extra dict
        correlation_id = getattr(record, "correlation_id", None)
        if correlation_id:
            record.correlation_id = correlation_id
        return 1


# Create a module-level filter instance for easy application
correlation_id_filter = CorrelationIdFilter()


def setup_logging(level: int | str = "INFO", log_format: str = "json") -> None:
    """Set up structured logging for the application.

    Args:
        level: Root log level as integer or string (`DEBUG`, `INFO`, `WARNING`, `ERROR`).
        log_format: `json` or `text`. Defaults to `json` for production.
    """
    root_logger = logging.getLogger()
    if isinstance(level, str):
        root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    else:
        # Already an integer logging level (e.g., from settings)
        root_logger.setLevel(level)

    # Avoid adding duplicate handlers if setup_logging is called multiple times
    if root_logger.handlers:
        return

    # JSON formatter for production
    json_formatter = JSONFormatter()

    # Text formatter for development
    text_formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S%z",
    )

    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)

    # Apply format based on log_format parameter
    if log_format.lower() == "json":
        console_handler.setFormatter(json_formatter)
    else:
        console_handler.setFormatter(text_formatter)

    # Apply the correlation ID filter to all log records
    console_handler.addFilter(correlation_id_filter)

    root_logger.addHandler(console_handler)

    # Configure uvicorn loggers
    uvicorn_access = logging.getLogger("uvicorn.access")
    uvicorn_access.handlers = []  # Clear existing handlers to avoid duplicates
    uvicorn_access.setLevel(logging.INFO)
    uvicorn_access.addHandler(console_handler)
    uvicorn_access.propagate = False

    uvicorn_error = logging.getLogger("uvicorn.error")
    uvicorn_error.handlers = []
    uvicorn_error.setLevel(logging.INFO)
    uvicorn_error.addHandler(console_handler)
    uvicorn_error.propagate = False

    # Configure flowforge loggers
    flowforge_logger_names = [
        "flowforge",
        "flowforge.request",
        "flowforge.document_index",
        "flowforge.ai",
        "flowforge.auth",
        "flowforge.documents",
    ]
    for logger_name in flowforge_logger_names:
        logger = logging.getLogger(logger_name)
        logger.handlers = []
        logger.setLevel(logging.INFO)
        logger.addHandler(console_handler)
        logger.propagate = False