"""Centralized application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"
ALLOWED_LOG_LEVELS = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}


class Settings(BaseSettings):
    """Typed application and database settings."""

    model_config = SettingsConfigDict(
        env_file=str(DEFAULT_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    APP_NAME: str = Field(default="EMR-RAG Medical Document Intelligence")
    APP_VERSION: str = Field(default="0.1.0")
    APP_ENV: str = Field(default="development")
    API_V1_PREFIX: str = Field(default="/api/v1")
    LOG_LEVEL: str = Field(default="INFO")
    CORS_ORIGINS: list[str] = Field(
        default_factory=lambda: ["http://127.0.0.1:5173", "http://localhost:5173"]
    )
    JWT_SECRET_KEY: Optional[SecretStr] = Field(default=None)
    JWT_EXPIRE_MINUTES: int = Field(default=60, ge=1, le=1440)
    LOGIN_RATE_LIMIT_MAX_ATTEMPTS: int = Field(default=10, ge=1, le=1000)
    LOGIN_RATE_LIMIT_WINDOW_SECONDS: int = Field(default=60, ge=1, le=3600)
    HEALTH_CHECK_TIMEOUT_SECONDS: float = Field(default=2.0, ge=0.2, le=15.0)

    @field_validator("CORS_ORIGINS")
    @classmethod
    def validate_cors_origins(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for origin in value:
            trimmed = origin.strip().rstrip("/")
            if not trimmed:
                continue
            if trimmed == "*":
                raise ValueError(
                    "Wildcard '*' is not permitted in CORS_ORIGINS; specify explicit origins."
                )
            if not (trimmed.startswith("http://") or trimmed.startswith("https://")):
                raise ValueError(
                    f"Invalid CORS origin {origin!r}; must start with http:// or https://."
                )
            cleaned.append(trimmed)
        return cleaned

    @field_validator("LOG_LEVEL")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in ALLOWED_LOG_LEVELS:
            raise ValueError(
                f"Invalid LOG_LEVEL {value!r}. Expected one of: {sorted(ALLOWED_LOG_LEVELS)}"
            )
        return normalized

    # PostgreSQL host/database
    POSTGRES_HOST: str = Field(default="127.0.0.1")
    POSTGRES_PORT: int = Field(default=5432, ge=1, le=65535)
    POSTGRES_DB: str = Field(default="emr_intelligence")

    # Administrative / migration role
    POSTGRES_USER: str = Field(default="emr_admin")
    POSTGRES_PASSWORD: Optional[SecretStr] = Field(default=None)

    # Non-superuser runtime role
    EMR_APP_USER: str = Field(default="emr_app")
    EMR_APP_PASSWORD: Optional[SecretStr] = Field(default=None)

    # Optional explicit URL overrides
    DATABASE_URL: Optional[SecretStr] = Field(default=None)
    ALEMBIC_DATABASE_URL: Optional[SecretStr] = Field(default=None)

    # SQLAlchemy pool configuration (local defaults)
    DB_POOL_SIZE: int = Field(default=5, ge=1)
    DB_MAX_OVERFLOW: int = Field(default=10, ge=0)
    DB_POOL_TIMEOUT: int = Field(default=30, ge=1)
    DB_POOL_RECYCLE: int = Field(default=1800, ge=60)
    DB_POOL_PRE_PING: bool = Field(default=True)
    DB_ECHO: bool = Field(default=False)

    # Private MinIO object storage
    MINIO_ENDPOINT: str = Field(default="127.0.0.1:9000")
    MINIO_ROOT_USER: str = Field(default="emr_minio_admin")
    MINIO_ROOT_PASSWORD: Optional[SecretStr] = Field(default=None)
    MINIO_BUCKET: str = Field(default="emr-documents")
    MINIO_SECURE: bool = Field(default=False)

    # Upload validation limits
    MAX_UPLOAD_SIZE_BYTES: int = Field(default=10 * 1024 * 1024, ge=1024)
    MAX_PDF_PAGES: int = Field(default=50, ge=1, le=500)

    # Redis & Celery background processing
    CELERY_BROKER_URL: str = Field(default="redis://127.0.0.1:6379/0")
    CELERY_RESULT_BACKEND: str = Field(default="redis://127.0.0.1:6379/1")

    # Document extraction & OCR
    PIPELINE_VERSION: str = Field(default="v1")
    OCR_MIN_CHAR_THRESHOLD: int = Field(default=40, ge=0)
    OCR_DPI: int = Field(default=200, ge=72, le=400)
    OCR_LANGUAGE: str = Field(default="eng")
    TESSERACT_CMD: Optional[str] = Field(default=None)

    # Chunking & separate embedding service
    CHUNKER_VERSION: str = Field(default="v1")
    CHUNK_MAX_CHARS: int = Field(default=1200, ge=200, le=8000)
    CHUNK_OVERLAP_CHARS: int = Field(default=150, ge=0, le=1000)
    CHUNK_PRESERVE_PAGE_BOUNDARIES: bool = Field(default=True)
    EMBEDDING_MODEL_ID: str = Field(default="BAAI/bge-small-en-v1.5")
    EMBEDDING_MODEL_REVISION: str = Field(default="main")
    EMBEDDING_DIMENSION: int = Field(default=384, ge=16, le=4096)
    EMBEDDING_PREPROCESSING_VERSION: str = Field(default="v1")
    EMBEDDING_BATCH_SIZE: int = Field(default=32, ge=1, le=256)
    EMBEDDING_LOCAL_FILES_ONLY: bool = Field(default=True)

    # ChromaDB vector index (derived and rebuildable)
    CHROMA_MODE: Literal["persistent", "http", "ephemeral"] = Field(default="persistent")
    CHROMA_PERSIST_DIR: str = Field(default=str(PROJECT_ROOT / "data" / "chroma"))
    CHROMA_HOST: str = Field(default="127.0.0.1")
    CHROMA_PORT: int = Field(default=8000, ge=1, le=65535)
    CHROMA_COLLECTION_PREFIX: str = Field(default="emr_chunks")

    # Local LLM / Model gateway (provider-neutral; MedGemma 2 E4B remains unverified until runtime/license/hardware checks)
    LLM_PROVIDER: Literal["ollama", "openai_compatible"] = Field(default="ollama")
    LLM_BASE_URL: str = Field(default="http://127.0.0.1:11434")
    LLM_API_KEY: Optional[SecretStr] = Field(default=None)
    LLM_MODEL_ID: str = Field(default="medgemma-2-e4b-unverified")
    LLM_MODEL_REVISION: str = Field(default="unverified")
    LLM_MODEL_VERIFIED: bool = Field(default=False)
    LLM_RUNTIME: str = Field(default="ollama")
    LLM_TIMEOUT_SECONDS: float = Field(default=30.0, ge=1.0, le=300.0)
    LLM_MAX_TOKENS: int = Field(default=1024, ge=64, le=8192)
    LLM_MAX_CONTEXT_CHARS: int = Field(default=8000, ge=500, le=64000)
    LLM_TEMPERATURE: float = Field(default=0.0, ge=0.0, le=1.0)
    LLM_NUM_GPU: Optional[int] = Field(default=None, ge=0, le=200)
    LLM_NUM_CTX: int = Field(default=4096, ge=512, le=131072)
    LLM_KEEP_ALIVE: str = Field(default="10m")
    PROMPT_VERSION: str = Field(default="grounded-emr-v1")

    # Query rewriting and expansion (Task 17)
    QUERY_REWRITE_ENABLED: bool = Field(default=True)
    QUERY_REWRITE_STRATEGY: Literal["original_only", "rewritten_only", "dual_rrf"] = Field(
        default="dual_rrf"
    )
    QUERY_REWRITE_USE_LLM: bool = Field(default=False)

    # Hybrid retrieval mode (Task 18)
    RETRIEVAL_MODE: Literal["hybrid", "dense_only", "sparse_only"] = Field(
        default="hybrid"
    )

    # Cross-encoder reranking (Task 19 — configurable and disabled until benchmarked)
    RERANKER_ENABLED: bool = Field(default=False)
    RERANKER_MODEL_ID: str = Field(default="cross-encoder/ms-marco-MiniLM-L-6-v2")
    RERANKER_MODEL_REVISION: str = Field(default="main")
    RERANKER_LOCAL_FILES_ONLY: bool = Field(default=True)
    RERANKER_CANDIDATE_K: int = Field(default=16, ge=1, le=50)
    RERANKER_DEVICE: Literal["cpu"] = Field(default="cpu")

    # Parent-child and context-aware retrieval (Task 20 — configurable until benchmarked)
    PARENT_CHILD_RETRIEVAL_ENABLED: bool = Field(default=False)
    CHILD_CHUNK_MAX_CHARS: int = Field(default=420, ge=150, le=1200)
    CHILD_CHUNK_OVERLAP_CHARS: int = Field(default=60, ge=0, le=400)

    # Temporal and contradiction-aware RAG (Task 21)
    TEMPORAL_RETRIEVAL_ENABLED: bool = Field(default=True)
    CONTRADICTION_DETECTION_ENABLED: bool = Field(default=True)
    TEMPORAL_PRECEDENCE_MODE: Literal[
        "neutral_preserve_both",
        "structured_over_unstructured",
        "newer_report_advisory",
    ] = Field(default="neutral_preserve_both")

    @model_validator(mode="after")
    def validate_chunk_budget(self) -> "Settings":
        if self.CHUNK_OVERLAP_CHARS >= self.CHUNK_MAX_CHARS:
            raise ValueError(
                "CHUNK_OVERLAP_CHARS must be strictly less than CHUNK_MAX_CHARS."
            )
        return self

    def _build_postgres_url(
        self,
        username: str,
        password: Optional[SecretStr],
        role_label: str,
    ) -> URL:
        if password is None or not password.get_secret_value():
            raise ValueError(
                f"Database password for {role_label} is not configured. "
                "Set it in .env or provide an explicit database URL."
            )
        return URL.create(
            drivername="postgresql+psycopg",
            username=username,
            password=password.get_secret_value(),
            host=self.POSTGRES_HOST,
            port=self.POSTGRES_PORT,
            database=self.POSTGRES_DB,
        )

    @property
    def sqlalchemy_database_url(self) -> URL:
        """Runtime SQLAlchemy URL using the non-superuser application role."""
        if self.DATABASE_URL and self.DATABASE_URL.get_secret_value():
            return make_url(self.DATABASE_URL.get_secret_value())
        return self._build_postgres_url(
            username=self.EMR_APP_USER,
            password=self.EMR_APP_PASSWORD,
            role_label="EMR_APP_PASSWORD",
        )

    @property
    def alembic_database_url(self) -> URL:
        """Migration SQLAlchemy URL using the administrative schema-owner role."""
        if self.ALEMBIC_DATABASE_URL and self.ALEMBIC_DATABASE_URL.get_secret_value():
            return make_url(self.ALEMBIC_DATABASE_URL.get_secret_value())
        return self._build_postgres_url(
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD,
            role_label="POSTGRES_PASSWORD",
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
