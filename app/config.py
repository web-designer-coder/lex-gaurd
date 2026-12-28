import re
from decimal import Decimal
from functools import lru_cache
from urllib.parse import urlsplit

from pydantic import AliasChoices, BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ModelPrice(BaseModel):
    input_per_token: Decimal = Field(ge=0, allow_inf_nan=False)
    output_per_token: Decimal = Field(ge=0, allow_inf_nan=False)


class Settings(BaseSettings):
    quality_max_claims: int = Field(default=3, ge=1, le=3)
    quality_max_characters: int = Field(default=900, ge=100, le=900)
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True, hide_input_in_errors=True)

    app_env: str = "development"
    database_url: str
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str
    public_origins: str = "http://localhost:5173"
    cookie_secure: bool = False
    session_minutes: int = 30
    oidc_issuer: str = ""
    oidc_audience: str = ""
    oidc_jwks_url: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_redirect_uri: str = ""
    model_cache_dir: str = ".local/models"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    inference_threads: int = 2
    inference_low_memory: bool = False
    rerank_min_score: float = -2.0
    answer_mode: str = "extractive"
    openai_api_key: SecretStr = SecretStr("")
    openai_answer_model: str = "gpt-4o-mini"
    anthropic_api_key: SecretStr = SecretStr("")
    gemini_api_key: SecretStr = SecretStr("")
    openrouter_api_key: SecretStr = Field(
        default=SecretStr(""), validation_alias=AliasChoices("OPENROUTER_API_KEY", "API_KEY"),
    )
    model_routes: list[str] = Field(default_factory=list, max_length=4)
    model_prices: dict[str, ModelPrice] = Field(default_factory=dict)
    shopify_shop_domain: str = ""
    shopify_admin_access_token: SecretStr = SecretStr("")
    shopify_client_id: str = ""
    shopify_client_secret: SecretStr = SecretStr("")
    shopify_api_version: str = ""
    shopify_tenant_slug: str = ""
    model_monthly_budget_microusd: int = Field(default=5_000_000, ge=0, le=1_000_000_000_000)
    model_cache_ttl_seconds: int = Field(default=300, ge=0, le=3600)
    model_timeout_seconds: float = Field(default=20, ge=1, le=90)
    model_output_tokens: int = Field(default=256, ge=64, le=2048)
    otlp_endpoint: str = ""
    langfuse_host: str = ""
    langfuse_public_key: SecretStr = SecretStr("")
    langfuse_secret_key: SecretStr = SecretStr("")
    mcp_allowed_hosts: str = "localhost,localhost:*,127.0.0.1,127.0.0.1:*,api,api:*"

    @model_validator(mode="after")
    def validate_security(self):
        if len(self.jwt_secret) < 32:
            raise ValueError("JWT_SECRET must contain at least 32 characters")
        shopify = (self.shopify_shop_domain, self.shopify_api_version, self.shopify_tenant_slug)
        oauth = (self.shopify_client_id, self.shopify_client_secret)
        if any((*shopify, *oauth, self.shopify_admin_access_token)):
            if not all(shopify) or (any(oauth) and not all(oauth)) or not (
                all(oauth) or self.shopify_admin_access_token
            ):
                raise ValueError("Configure Shopify domain, version and workspace with client credentials or an access token")
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]*\.myshopify\.com", self.shopify_shop_domain):
                raise ValueError("Use a canonical myshopify.com store domain without a URL or path")
            if not re.fullmatch(r"20[0-9]{2}-(01|04|07|10)", self.shopify_api_version) or self.shopify_api_version < "2026-04":
                raise ValueError("Shopify requires a stable API version supporting refund idempotency, 2026-04 or later")
        if self.app_env == "production" and not self.cookie_secure:
            raise ValueError("Production requires secure cookies")
        if any((self.oidc_issuer, self.oidc_audience, self.oidc_jwks_url)) and not all(
            (self.oidc_issuer, self.oidc_audience, self.oidc_jwks_url)
        ):
            raise ValueError("Configure all OIDC settings together")
        if self.session_minutes < 1:
            raise ValueError("Session duration must be positive")
        if self.inference_threads < 1 or self.answer_mode not in {"extractive", "openai", "gateway"}:
            raise ValueError("Invalid inference configuration")
        if self.answer_mode == "openai" and not self.openai_api_key:
            raise ValueError("OpenAI answer mode requires OPENAI_API_KEY")
        if self.answer_mode == "gateway" and not self.model_routes:
            raise ValueError("Gateway answer mode requires MODEL_ROUTES")
        keys = self.provider_keys
        for route in self.hosted_routes:
            provider, _, model = route.partition("/")
            if not model or not keys.get(provider):
                raise ValueError("Each model route needs a supported provider, model and API key")
        if len(set(self.hosted_routes)) != len(self.hosted_routes):
            raise ValueError("Model routes must be unique")
        langfuse = (self.langfuse_host, self.langfuse_public_key, self.langfuse_secret_key)
        if any(langfuse) and not all(langfuse):
            raise ValueError("Configure the Langfuse host and both keys together")
        for endpoint in (self.otlp_endpoint, self.langfuse_host):
            if endpoint:
                url = urlsplit(endpoint)
                local = url.hostname in {"localhost", "127.0.0.1", "::1"}
                if (url.scheme != "https" and not (local and url.scheme == "http")) or (
                    not url.hostname or url.username or url.password or url.query or url.fragment
                ):
                    raise ValueError("Configure a valid HTTPS telemetry endpoint or HTTP loopback")
        browser = (self.oidc_client_id, self.oidc_client_secret, self.oidc_redirect_uri)
        if any(browser) and not (all(browser) and self.oidc_issuer and self.origins):
            raise ValueError("Browser SSO requires client credentials, redirect URI and issuer")
        if self.oidc_issuer and not self.oidc_issuer.startswith("https://"):
            raise ValueError("OIDC issuer must use HTTPS")
        if self.oidc_jwks_url and not self.oidc_jwks_url.startswith("https://"):
            raise ValueError("OIDC JWKS URL must use HTTPS")
        return self

    @property
    def hosted_routes(self) -> list[str]:
        if self.answer_mode == "gateway":
            return self.model_routes
        if self.answer_mode == "openai":
            return [f"openai/{self.openai_answer_model}"]
        return []

    @property
    def provider_keys(self) -> dict[str, str]:
        return {
            "openai": self.openai_api_key.get_secret_value(),
            "anthropic": self.anthropic_api_key.get_secret_value(),
            "gemini": self.gemini_api_key.get_secret_value(),
            "openrouter": self.openrouter_api_key.get_secret_value(),
        }

    @property
    def origins(self) -> list[str]:
        return [
            origin.strip().rstrip("/")
            for origin in self.public_origins.split(",")
            if origin.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
