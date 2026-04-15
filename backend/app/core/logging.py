import json
import logging
import sys
from datetime import datetime, timezone


class JsonFormatter(logging.Formatter):
    """Emit log records as single-line JSON for easy parsing."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        # Attach any extra fields passed via logger.info("...", extra={...})
        for key, value in record.__dict__.items():
            if key in ("args", "asctime", "created", "exc_info", "exc_text",
                       "filename", "funcName", "levelname", "levelno", "lineno",
                       "module", "msecs", "message", "msg", "name", "pathname",
                       "process", "processName", "relativeCreated", "stack_info",
                       "thread", "threadName", "taskName"):
                continue
            payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    # Clear any handlers added by uvicorn or libraries to avoid double output
    root.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(level.upper())

    # Quiet down noisy third-party loggers
    logging.getLogger("httpx").setLevel("WARNING")
    logging.getLogger("httpcore").setLevel("WARNING")