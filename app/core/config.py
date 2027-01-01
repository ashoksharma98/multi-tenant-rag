from pydantic import computed_field, model_validator
from pydantic_core import MultiHostUrl
from pydantic_settings import BaseSettings, SettingsConfigDict

# Values that appear in docs/examples and must never be used as a real key.
_PLACEHOLDER_SECRET_PREFIXES = ("change-me", "changeme", "super_secret", "your-secret", "secret")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )

    ENVIRONMENT: str = "development"
    PROJECT_NAME: str = "Multi-Tenant Enterprise AI Engine"
    # Required, with deliberately NO default: a hardcoded fallback in a public
    # repo would be a publicly known JWT signing key. Generate one with:
    #   python -c "import secrets; print(secrets.token_urlsafe(48))"
    SECRET_KEY: str

    # Origins the browser-based frontend is allowed to call this API from.
    # Only matters when the FE is served from a different origin than the
    # API (e.g. the Vite dev server) -- if a reverse proxy serves both under
    # one origin in production, this list is irrelevant there. Comma-separated
    # in the env var, e.g. "http://localhost:5173,https://app.example.com".
    BACKEND_CORS_ORIGINS: str = "http://localhost:5173"

    @model_validator(mode="after")
    def _reject_insecure_config(self) -> "Settings":
        # Enforced in EVERY environment (not just production): the default
        # ENVIRONMENT is "development", so gating on it would fail open.
        key = self.SECRET_KEY.strip().lower()
        if len(self.SECRET_KEY) < 32 or key.startswith(_PLACEHOLDER_SECRET_PREFIXES):
            raise ValueError(
                "SECRET_KEY must be a random value of at least 32 characters (not a "
                "placeholder). Generate one with: "
                'python -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
        if (
            self.ENVIRONMENT.lower() != "development"
            and self.POSTGRES_PASSWORD == "postgres"
            and self.POSTGRES_SERVER not in ("localhost", "127.0.0.1", "db")
        ):
            raise ValueError("POSTGRES_PASSWORD must not be the default for a remote database.")
        return self

    @computed_field  # type: ignore[prop-decorator]
    @property
    def DB_REQUIRES_SSL(self) -> bool:
        return self.POSTGRES_SERVER not in ("localhost", "127.0.0.1", "db", "postgres")

    @computed_field  # type: ignore[prop-decorator]
    @property
    def CORS_ORIGINS(self) -> list[str]:
        return [origin.strip() for origin in self.BACKEND_CORS_ORIGINS.split(",") if origin.strip()]

    # Auth / JWT
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    INVITE_EXPIRE_HOURS: int = 72

    # A PDF page with fewer letters and digits than this is not indexed: it is
    # most likely a scan whose only text is a page number or a stray label.
    PDF_MIN_PAGE_CHARS: int = 30

    # Refuse to answer, without calling the LLM, when the best chunk's cosine
    # similarity to the question is below this and no chunk matches by keyword.
    # Chosen with evals/refusal_sweep.py for text-embedding-3-small; another
    # embedding model needs its own value. -1 turns refusal off.
    RAG_MIN_SIMILARITY: float = 0.35

    # Reorder the top fused results with a cross-encoder (app/services/reranker.py).
    # Better ranking for more latency: see "Reranking" in the README.
    RERANK_ENABLED: bool = False
    RERANK_CANDIDATES: int = 20
    RERANK_MODEL_DIR: str = "models/reranker"
    RERANK_THREADS: int = 4

    # Observability
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: str = "json"  # or "text", easier to read while developing
    SQL_ECHO: bool = False  # logs every statement WITH its parameters: development only
    # Base URL of an OTLP/HTTP collector. Unset = tracing off.
    OTEL_EXPORTER_OTLP_ENDPOINT: str | None = None
    OTEL_EXPORTER_OTLP_HEADERS: str = ""  # "name=value,name=value", e.g. for authentication
    # USD per million tokens, as {"model": [input, output]}. Prices change, so
    # there are no defaults; without one, a request's cost is recorded as unknown.
    MODEL_PRICES_USD_PER_1M: dict[str, tuple[float, float]] = {}

    # Database connection parameters
    POSTGRES_SERVER: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = "postgres"
    POSTGRES_PASSWORD: str = "postgres"
    POSTGRES_DB: str = "ai_engine_db"

    # Owner role, used only by Alembic. POSTGRES_USER should be the restricted
    # `ai_engine_app` role: row-level security doesn't bind superusers or
    # BYPASSRLS roles. Unset = migrate as POSTGRES_USER.
    POSTGRES_MIGRATION_USER: str | None = None
    POSTGRES_MIGRATION_PASSWORD: str | None = None

    # Redis configuration
    REDIS_HOST: str = "127.0.0.1"
    REDIS_PORT: int = 6379
    REDIS_DB: int = 0
    # Separate logical DB for rate-limit counters so they never collide with
    # Celery broker/result keys (e.g. an operator flushing one doesn't nuke the other).
    REDIS_RATE_LIMIT_DB: int = 1

    # Rate limiting
    # Only trust X-Forwarded-For when actually behind a reverse proxy that sets it
    # itself -- otherwise a client can spoof it to dodge per-IP limits entirely.
    TRUST_PROXY_HEADERS: bool = False

    RATE_LIMIT_SIGNUP_PER_IP: int = 5
    RATE_LIMIT_SIGNUP_PER_IP_WINDOW_SECONDS: int = 3600

    RATE_LIMIT_LOGIN_PER_IP: int = 10
    RATE_LIMIT_LOGIN_PER_IP_WINDOW_SECONDS: int = 60
    RATE_LIMIT_LOGIN_PER_EMAIL: int = 5
    RATE_LIMIT_LOGIN_PER_EMAIL_WINDOW_SECONDS: int = 60

    RATE_LIMIT_REFRESH_PER_IP: int = 20
    RATE_LIMIT_REFRESH_PER_IP_WINDOW_SECONDS: int = 60

    # Shared budget across every AI-costly endpoint (upload/search/rag/chat) --
    # what matters for abuse protection is aggregate load, not per-route counts.
    RATE_LIMIT_AI_PER_TENANT: int = 60
    RATE_LIMIT_AI_PER_TENANT_WINDOW_SECONDS: int = 60
    RATE_LIMIT_AI_PER_USER: int = 20
    RATE_LIMIT_AI_PER_USER_WINDOW_SECONDS: int = 60

    # Every authenticated request of a tenant, whatever the route.
    RATE_LIMIT_API_PER_TENANT: int = 600
    RATE_LIMIT_API_PER_TENANT_WINDOW_SECONDS: int = 60

    # Coarse, generous baseline applied to every request regardless of route.
    RATE_LIMIT_GLOBAL_PER_IP: int = 300
    RATE_LIMIT_GLOBAL_PER_IP_WINDOW_SECONDS: int = 60

    # Credits
    # Default trial plan, seeded by the credit-system migration and assigned
    # to every new tenant at signup. Tune via the `plans` table, not these --
    # these are only the seed values used the first time that row is created.
    DEFAULT_PLAN_CODE: str = "trial"
    DEFAULT_PLAN_CREDIT_GRANT: int = 200
    DEFAULT_PLAN_TRIAL_DAYS: int = 7

    # Credit cost per 1,000 tokens, by token type (tiktoken-estimated, not
    # provider-billed). Completion costs more than prompt; embeddings are cheapest --
    # mirrors how real LLM provider pricing is usually shaped. Tune freely; this
    # is the only place "how much does X cost" is defined.
    CREDIT_COST_PER_1K_PROMPT_TOKENS: float = 1.0
    CREDIT_COST_PER_1K_COMPLETION_TOKENS: float = 2.0
    CREDIT_COST_PER_1K_EMBEDDING_TOKENS: float = 0.1
    CREDIT_MIN_CHARGE_PER_REQUEST: int = 1
    # Held back for each request still running, whose real cost isn't known yet.
    # About what a typical chat answer costs.
    CREDIT_RESERVE_PER_REQUEST: int = 3

    # Where uploaded files are kept. The API and the worker must share it.
    STORAGE_DIR: str = "storage"
    MAX_UPLOAD_SIZE_BYTES: int = 10 * 1024 * 1024

    # Azure OpenAI parameters
    OPENAI_RESOURCE_NAME: str | None = None
    OPENAI_DEPLOYMENT_ID: str | None = None
    AZURE_OPENAI_ENDPOINT: str | None = None
    OPENAI_API_KEY: str | None = None
    OPENAI_API_VERSION: str = "2024-02-15-preview"
    AZURE_OPENAI_EMBEDDING_DEPLOYMENT: str = "text-embedding-3-small"

    # Groq LLM
    GROQ_API_KEY: str | None = None
    GROQ_MODEL: str = "openai/gpt-oss-120b"  # "llama-3.3-70b-versatile"

    # Active LLM Provider (tried first; the other configured provider is used
    # as an automatic failover -- see FailoverLLMService)
    LLM_PROVIDER: str = "groq"

    # How long to wait on one provider before treating it as unresponsive and
    # failing over to the next. Applied as the SDK client's own request
    # timeout, so a hung connection is caught the same way a hard error is.
    LLM_PROVIDER_TIMEOUT_SECONDS: float = 20.0

    # Circuit breaker: after this many consecutive failures, stop trying a
    # provider for `cooldown_seconds` and go straight to the next one, instead
    # of paying its timeout on every single request while it's down. Shared
    # via Redis across all app/worker processes (same rationale as rate
    # limiting -- see app/core/rate_limit.py).
    LLM_CIRCUIT_FAILURE_THRESHOLD: int = 3
    LLM_CIRCUIT_COOLDOWN_SECONDS: int = 30

    @computed_field  # type: ignore[prop-decorator]
    @property
    def CELERY_BROKER_URL(self) -> str:
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/{self.REDIS_DB}"

    # Async Database URI construction
    @computed_field  # type: ignore[prop-decorator]
    @property
    def ASYNC_DATABASE_URI(self) -> str:
        return self._database_uri(self.POSTGRES_USER, self.POSTGRES_PASSWORD)

    @property
    def MIGRATION_DATABASE_URI(self) -> str:
        return self._database_uri(
            self.POSTGRES_MIGRATION_USER or self.POSTGRES_USER,
            self.POSTGRES_MIGRATION_PASSWORD or self.POSTGRES_PASSWORD,
        )

    def _database_uri(self, username: str, password: str) -> str:
        return str(
            MultiHostUrl.build(
                scheme="postgresql+asyncpg",
                username=username,
                password=password,
                host=self.POSTGRES_SERVER,
                port=self.POSTGRES_PORT,
                path=self.POSTGRES_DB,
            )
        )


settings = Settings()  # type: ignore[call-arg]  # SECRET_KEY comes from the environment
