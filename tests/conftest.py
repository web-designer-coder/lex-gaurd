"""Keep offline tests independent of an operator's live provider configuration."""

import pytest

from app.config import Settings, get_settings


@pytest.fixture(autouse=True)
def isolated_provider_configuration(monkeypatch):
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    for name in (
        "ANSWER_MODE", "MODEL_ROUTES", "MODEL_PRICES", "API_KEY", "OPENROUTER_API_KEY",
        "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY",
        "MODEL_OUTPUT_TOKENS", "MODEL_TIMEOUT_SECONDS",
        "SHOPIFY_SHOP_DOMAIN", "SHOPIFY_ADMIN_ACCESS_TOKEN", "SHOPIFY_API_VERSION", "SHOPIFY_TENANT_SLUG",
        "SHOPIFY_CLIENT_ID", "SHOPIFY_CLIENT_SECRET",
    ):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
