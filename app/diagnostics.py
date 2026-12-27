"""Keep request-derived text and stack traces out of dependency diagnostics."""

import logging

logger = logging.getLogger("policyguard.dependencies")

# These libraries handle raw prompts, RPC bodies, SQL, files or credentials.
PAYLOAD_LOGGERS = (
    "openai", "httpx", "httpcore", "mcp", "sqlalchemy", "asyncpg",
    "authlib", "python_multipart", "multipart", "pypdf", "fastembed",
    "presidio-analyzer", "presidio-anonymizer", "langgraph", "langsmith", "uvicorn.access",
    "LiteLLM", "LiteLLM Router", "LiteLLM Proxy", "litellm", "opentelemetry",
)


class SafeDependencyHandler(logging.Handler):
    def __init__(self, dependency: str):
        super().__init__(logging.WARNING)
        self.dependency = dependency

    def emit(self, record: logging.LogRecord):
        logger.log(record.levelno, "dependency=%s event=library_warning_or_error", self.dependency)


def configure_diagnostics():
    for name in PAYLOAD_LOGGERS:
        dependency = logging.getLogger(name)
        dependency.handlers = [SafeDependencyHandler(name)]
        dependency.propagate = False
