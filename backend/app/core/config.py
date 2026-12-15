import json
from typing import Annotated

import cloudinary
from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# Cloud providers that can appear in LLM_CHAIN_ORDER_* (see app/core/llm_client.py).
LLM_CHAIN_PROVIDERS = ("cerebras", "groq", "openrouter", "gemini")
# Embedding providers (see app/services/embedding_service.py).
EMBEDDING_PROVIDERS = ("local", "huggingface")

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    APP_NAME: str = "Idea Vault"
    APP_VERSION: str = "0.1.0"
    DEBUG: bool = False

    # Observability — Sentry error tracking. Fully inert when SENTRY_DSN is empty,
    # so local dev and tests are unaffected until a DSN is provided (e.g. on Render).
    SENTRY_DSN: str = ""
    SENTRY_ENVIRONMENT: str = "development"
    SENTRY_TRACES_SAMPLE_RATE: float = 0.1
    SENTRY_RELEASE: str = ""
    # Set by Render on every deploy (the Git commit being run). Reported by
    # /health so the post-deploy smoke job can tell the new build is live, and
    # used as the Sentry release when SENTRY_RELEASE is not set by hand.
    RENDER_GIT_COMMIT: str = ""

    # Langfuse — LLM observability (traces + user feedback). Inert unless BOTH
    # keys are set. Both live server-side; nothing Langfuse-related is exposed to
    # the browser (feedback scores are written from the backend).
    LANGFUSE_PUBLIC_KEY: str = ""
    LANGFUSE_SECRET_KEY: str = ""
    LANGFUSE_HOST: str = "https://cloud.langfuse.com"

    # Database (PostgreSQL)
    DATABASE_URL: str = "postgresql+asyncpg://idea_user:idea_pass@localhost:5432/idea_vault_auth"

    # Security
    SECRET_KEY: str = "change-me-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 180

    # MongoDB
    MONGO_URI: str = "mongodb://idea_user:idea_pass@localhost:27017/idea_vault?authSource=admin"
    MONGO_DB_NAME: str = "idea_vault"

    # Redis
    REDIS_URL: str = "redis://localhost:6379"

    # Rate limiting
    RATE_LIMIT_MAX_ATTEMPTS: int = 5
    RATE_LIMIT_WINDOW_SECONDS: int = 900

    # CORS — accepts JSON array OR plain comma-separated string from env.
    # NoDecode stops pydantic-settings from JSON-decoding the env value itself
    # (which crashed startup on the comma form); the validator below parses both.
    ALLOWED_ORIGINS: Annotated[list[str], NoDecode] = ["http://localhost:3000"]

    @property
    def sentry_release(self) -> str | None:
        return self.SENTRY_RELEASE or self.RENDER_GIT_COMMIT or None

    @field_validator("ALLOWED_ORIGINS", mode="before")
    @classmethod
    def parse_allowed_origins(cls, v: object) -> list[str]:
        if isinstance(v, list):
            return v
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("["):
                return json.loads(v)
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    # Google OAuth
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:8000/api/auth/google/callback"
    FRONTEND_URL: str = "http://localhost:3000"

    # Resend — transactional email
    RESEND_API_KEY: str = ""
    # Use a verified sender domain in production, e.g. "Idea Vault <noreply@yourdomain.com>"
    EMAIL_FROM: str = "Idea Vault <onboarding@resend.dev>"
    # Dev-only override: when set, ALL outgoing emails are delivered to this
    # address instead of the real recipient. Remove in production.
    EMAIL_OVERRIDE_TO: str = ""

    # LLM — switch providers by changing LLM_PROVIDER in .env
    # Supported: "ollama" (local) | "openrouter" (deployed) | "openai" | "anthropic"
    LLM_PROVIDER: str = "ollama"
    # Ollama base URL — override in docker-compose to reach the Mac host.
    # Local (outside Docker): http://localhost:11434/v1
    # Inside Docker:          http://host.docker.internal:11434/v1
    LLM_OLLAMA_BASE_URL: str = "http://localhost:11434/v1"
    LLM_OLLAMA_MODEL: str = "qwen3:14b"

    # Embeddings: all-MiniLM-L6-v2 (384 dimensions), either
    #   "local"       — run by the backend itself (ONNX via FastEmbed, ~140 MB RAM), or
    #   "huggingface" — Hugging Face's Inference API (needs HUGGINGFACE_API_TOKEN and credit).
    # Both give identical vectors, so switching needs no re-embedding (BUG-013).
    EMBEDDING_PROVIDER: str = "huggingface"
    HUGGINGFACE_API_TOKEN: str = ""
    # Folder holding the local model. Set in the Docker image, where the model is
    # downloaded at build time; then it is only read from disk, never downloaded.
    # Empty (local development): FastEmbed downloads it to its default cache.
    EMBEDDING_MODEL_DIR: str = ""

    @field_validator("EMBEDDING_PROVIDER")
    @classmethod
    def validate_embedding_provider(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in EMBEDDING_PROVIDERS:
            raise ValueError(f"must be one of {list(EMBEDDING_PROVIDERS)}")
        return v
    # Fast/small models used exclusively for intent classification (cheap, low-latency).
    LLM_CLASSIFIER_MODEL_OLLAMA: str = "qwen3:4b"
    LLM_OPENAI_MODEL: str = "gpt-4o-mini"
    LLM_ANTHROPIC_MODEL: str = "claude-3-5-haiku-20241022"
    OPENROUTER_API_KEY: str = ""
    OPENAI_API_KEY: str = ""
    ANTHROPIC_API_KEY: str = ""

    # Cross-provider LLM failover (all free tiers, all OpenAI-compatible).
    # When LLM_PROVIDER=openrouter, generation/classifier calls try the providers
    # in LLM_CHAIN_ORDER_* order, spilling over on rate-limit/5xx/retired model.
    # Each provider is a separate account = a separate rate-limit bucket, so
    # capacity stacks. Only providers whose API key is set are included, so this
    # is safe to enable incrementally (set one key, or all three).
    GROQ_API_KEY: str = ""
    CEREBRAS_API_KEY: str = ""
    # Google Gemini through its OpenAI-compatible endpoint (free key from Google AI Studio).
    # Free-tier data may be used by Google to improve its products.
    GEMINI_API_KEY: str = ""
    # Groq's llama-3.3-70b-versatile intermittently returns HTTP 400
    # `tool_use_failed` on the agent — its tool-call output fails Groq's strict
    # server-side validator. gpt-oss-120b is a Groq production model that's
    # tool-reliable, so the (tool-using) STANDARD tier uses it; the FAST tier
    # does no tool calling, so it keeps the small, quick llama-3.1-8b-instant.
    LLM_GROQ_MODEL_STANDARD: str = "openai/gpt-oss-120b"
    LLM_GROQ_MODEL_FAST: str = "llama-3.1-8b-instant"
    # Cerebras retired the Llama models from its free/shared endpoint (they moved
    # to paid Dedicated Endpoints), which is why the old IDs returned 404. The
    # current production model on the public endpoint is gpt-oss-120b — fast and
    # tool-capable — so it serves both tiers. (Preview models like gemma-4-31b
    # exist too but "may be discontinued on short notice", so we avoid them.)
    LLM_CEREBRAS_MODEL_STANDARD: str = "gpt-oss-120b"
    LLM_CEREBRAS_MODEL_FAST: str = "gpt-oss-120b"
    LLM_OPENROUTER_MODEL_STANDARD: str = "openai/gpt-oss-120b:free"
    LLM_OPENROUTER_MODEL_FAST: str = "openai/gpt-oss-20b:free"
    # Google's "-latest" aliases follow its current Flash models; pin an exact model on
    # Render if one behaves better. Flash-Lite has the most free daily requests (FAST).
    LLM_GEMINI_MODEL_STANDARD: str = "gemini-flash-latest"
    LLM_GEMINI_MODEL_FAST: str = "gemini-flash-lite-latest"
    # Failover order per tier: comma-separated names from cerebras, groq, openrouter, gemini.
    # A provider left out is not used; one without an API key is skipped.
    LLM_CHAIN_ORDER_STANDARD: Annotated[list[str], NoDecode] = ["cerebras", "groq", "openrouter", "gemini"]
    LLM_CHAIN_ORDER_FAST: Annotated[list[str], NoDecode] = ["groq", "cerebras", "openrouter", "gemini"]

    # Free models are retired or turned paid without notice, so every cloud model
    # name and the failover order are set in Render's environment (no deploy needed).
    # A blank or misspelt value stops startup with a clear error instead of
    # silently running with a broken chain.
    @field_validator(
        "LLM_GROQ_MODEL_STANDARD",
        "LLM_GROQ_MODEL_FAST",
        "LLM_CEREBRAS_MODEL_STANDARD",
        "LLM_CEREBRAS_MODEL_FAST",
        "LLM_OPENROUTER_MODEL_STANDARD",
        "LLM_OPENROUTER_MODEL_FAST",
        "LLM_GEMINI_MODEL_STANDARD",
        "LLM_GEMINI_MODEL_FAST",
    )
    @classmethod
    def require_model_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("model name must not be blank")
        return v

    @field_validator("LLM_CHAIN_ORDER_STANDARD", "LLM_CHAIN_ORDER_FAST", mode="before")
    @classmethod
    def parse_chain_order(cls, v: object) -> object:
        if isinstance(v, str):
            return [name.strip().lower() for name in v.split(",") if name.strip()]
        return v

    @field_validator("LLM_CHAIN_ORDER_STANDARD", "LLM_CHAIN_ORDER_FAST")
    @classmethod
    def validate_chain_order(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError(f"needs at least one provider: {', '.join(LLM_CHAIN_PROVIDERS)}")
        unknown = [name for name in v if name not in LLM_CHAIN_PROVIDERS]
        if unknown:
            raise ValueError(f"unknown provider(s) {unknown}; use {', '.join(LLM_CHAIN_PROVIDERS)}, comma-separated")
        if len(set(v)) != len(v):
            raise ValueError("a provider is listed more than once")
        return v

    # Cloudinary — image storage
    CLOUDINARY_CLOUD_NAME: str = ""
    CLOUDINARY_API_KEY: str = ""
    CLOUDINARY_API_SECRET: str = ""

    def configure_cloudinary(self) -> None:
        """Configure the Cloudinary SDK with credentials from settings.

        Called once at app startup (lifespan). All subsequent calls to
        cloudinary.uploader.upload / destroy will use these credentials.
        """
        cloudinary.config(
            cloud_name=self.CLOUDINARY_CLOUD_NAME,
            api_key=self.CLOUDINARY_API_KEY,
            api_secret=self.CLOUDINARY_API_SECRET,
            secure=True,  # Always use HTTPS URLs
        )


settings = Settings()
