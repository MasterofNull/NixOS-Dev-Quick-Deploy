import os

from core.config import *  # noqa: F401,F403
from core.config import Config, _enforce_startup_env, _read_secret, _require_env  # noqa: F401

_DEFAULT_LITELLM_PORT = os.getenv("LITELLM_PORT", "4000").strip() or "4000"
_DEFAULT_OTLP_HTTP_PORT = os.getenv("OTLP_HTTP_PORT", "4318").strip() or "4318"

LITELLM_URL = os.getenv("LITELLM_URL", f"http://127.0.0.1:{_DEFAULT_LITELLM_PORT}").strip().rstrip("/")
USE_LITELLM_ROUTING = os.getenv("USE_LITELLM_ROUTING", "true").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}
OTEL_EXPORTER_OTLP_ENDPOINT = os.getenv(
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    f"http://127.0.0.1:{_DEFAULT_OTLP_HTTP_PORT}/v1/traces",
).strip()

if not hasattr(Config, "LITELLM_URL"):
    Config.LITELLM_URL = LITELLM_URL
if not hasattr(Config, "USE_LITELLM_ROUTING"):
    Config.USE_LITELLM_ROUTING = USE_LITELLM_ROUTING
if not hasattr(Config, "OTEL_EXPORTER_OTLP_ENDPOINT"):
    Config.OTEL_EXPORTER_OTLP_ENDPOINT = OTEL_EXPORTER_OTLP_ENDPOINT
