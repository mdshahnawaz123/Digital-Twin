"""Masterplan Twin - Structured Logging and Security Sanitization.

Provides:
- Daily rotating log file at <data_dir>/logs/masterplan.log (max 10MB, up to 7 backups).
- Security log filter that scrubs API keys, passwords, and session tokens.
- Circular buffer tracking the last 20 warning/error records for diagnostics.
- FastAPI middleware logging request_id, endpoint, status_code, and latency.
"""

import re
import sys
import time
import uuid
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from collections import deque
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

# Circular buffer for recent warning/error events (max 20)
RECENT_ERRORS: deque = deque(maxlen=20)

# Sensitive patterns to redact
REDACTION_PATTERNS = [
    # Google API keys
    (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "[REDACTED]"),
    # Anthropic API keys
    (re.compile(r"sk-ant-[0-9A-Za-z\-_]{20,}"), "[REDACTED]"),
    # OpenAI / generic sk- API keys
    (re.compile(r"sk-[0-9A-Za-z\-_]{20,}"), "[REDACTED]"),
    # Password parameters (e.g. password=..., "password": "...")
    (re.compile(r'(?i)(password["\':\s=]+)([^"\'\s&,]+)'), r"\1[REDACTED]"),
    # Session tokens / cookie values
    (re.compile(r'(?i)(session["\':\s=]+)([^"\'\s&,]+)'), r"\1[REDACTED]"),
    (re.compile(r'(?i)(token["\':\s=]+)([^"\'\s&,]+)'), r"\1[REDACTED]"),
    # Bearer tokens
    (re.compile(r'(?i)(Bearer\s+)[A-Za-z0-9_\-\.]+'), r"\1[REDACTED]"),
]


class SensitiveDataScrubberFilter(logging.Filter):
    """Logging filter that scrubs credentials, tokens, and keys from all log messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self.scrub_text(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: self.scrub_text(v) if isinstance(v, str) else v for k, v in record.args.items()}
            elif isinstance(record.args, (list, tuple)):
                record.args = tuple(self.scrub_text(v) if isinstance(v, str) else v for v in record.args)

        # Track warning and error records in memory buffer
        if record.levelno >= logging.WARNING:
            RECENT_ERRORS.append({
                "timestamp": logging.Formatter().formatTime(record, "%Y-%m-%dT%H:%M:%S"),
                "level": record.levelname,
                "message": str(record.msg),
            })

        return True

    @classmethod
    def scrub_text(cls, text: str) -> str:
        for pattern, replacement in REDACTION_PATTERNS:
            text = pattern.sub(replacement, text)
        return text


def setup_structured_logging(logs_dir: Path) -> logging.Logger:
    """Configures structured file and console logging."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "masterplan.log"

    app_logger = logging.getLogger("masterplan")
    app_logger.setLevel(logging.INFO)

    # Check existing file handlers; replace if targeting a different logs_dir
    has_target_file_handler = False
    for h in list(app_logger.handlers):
        if isinstance(h, RotatingFileHandler):
            try:
                if Path(h.baseFilename).resolve() == log_file.resolve():
                    has_target_file_handler = True
                else:
                    h.close()
                    app_logger.removeHandler(h)
            except Exception:
                pass

    if not has_target_file_handler:
        scrubber = SensitiveDataScrubberFilter()

        # File handler: rotating 10 MB, up to 7 backups
        file_handler = RotatingFileHandler(
            str(log_file),
            maxBytes=10 * 1024 * 1024,
            backupCount=7,
            encoding="utf-8",
        )
        file_formatter = logging.Formatter(
            fmt="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
        file_handler.setFormatter(file_formatter)
        file_handler.addFilter(scrubber)
        app_logger.addHandler(file_handler)

    has_console = any(
        isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler)
        for h in app_logger.handlers
    )
    if not has_console:
        console_handler = logging.StreamHandler(sys.stdout)
        console_formatter = logging.Formatter(
            fmt="%(asctime)s [%(levelname)s] %(message)s",
            datefmt="%H:%M:%S",
        )
        console_handler.setFormatter(console_formatter)
        console_handler.addFilter(scrubber)
        app_logger.addHandler(console_handler)

    return app_logger


class StructuredLoggingMiddleware(BaseHTTPMiddleware):
    """FastAPI middleware that adds request_id and logs request duration and status."""

    async def dispatch(self, request: Request, call_next):
        req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = req_id

        start_time = time.perf_counter()
        response: Response = await call_next(request)
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)

        response.headers["X-Request-ID"] = req_id

        logger = logging.getLogger("masterplan")
        # Format: request_id, method, path, status_code, duration_ms
        msg = f"req_id={req_id} method={request.method} path={request.url.path} status={response.status_code} duration_ms={duration_ms}"

        if response.status_code >= 500:
            logger.error(msg)
        elif response.status_code >= 400:
            logger.warning(msg)
        else:
            logger.info(msg)

        return response
