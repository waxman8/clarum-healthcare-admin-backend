import os
from pydantic_settings import BaseSettings
from pydantic import field_validator


class Settings(BaseSettings):
    # SQLite for local dev; override with postgresql+asyncpg://... for staging/prod
    DATABASE_URL: str = "sqlite+aiosqlite:///./healthcare.db"
    SECRET_KEY: str = "demo-secret-key-change-in-production-abc123xyz"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480
    FRONTEND_URL: str = "http://localhost:5173"
    # Local-only convenience for the mock messaging gateway. Never enable this
    # for a shared or production database.
    DEV_AUTO_FILL_MAGIC_LINK_TOKEN: bool = True
    # 32-byte hex key for AES-256-GCM encryption of TOTP secrets
    # Generate with: python -c "import secrets; print(secrets.token_hex(32))"
    MFA_ENCRYPTION_KEY: str = "0000000000000000000000000000000000000000000000000000000000000000"

    model_config = {"env_file": os.getenv("ENV_FILE", ".env")}

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def fix_postgres_protocol(cls, v: str) -> str:
        if v.startswith("postgres://"):
            v = v.replace("postgres://", "postgresql+asyncpg://", 1)
        if v.startswith("postgresql://") and "+asyncpg" not in v:
            v = v.replace("postgresql://", "postgresql+asyncpg://", 1)
        
        return v

    @property
    def is_sqlite(self) -> bool:
        return self.DATABASE_URL.startswith("sqlite")

    @property
    def expose_dev_magic_link_token(self) -> bool:
        return self.is_sqlite and self.DEV_AUTO_FILL_MAGIC_LINK_TOKEN


settings = Settings()
