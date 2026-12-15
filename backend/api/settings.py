"""Settings_Loader (Requirements 1.1, 1.2, 1.5, 1.6, 1.8, 18.13).

All deployment settings come from environment variables. A missing or malformed value stops
startup with a message that names the variable. Values injected by AWS Secrets Manager through
ECS arrive as ordinary environment variables, so no extra code path is needed (Req 1.6).
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict
from watermark_core.profiles import InvalidProfileConfig, RobustnessProfile, load_profiles

#: Development default of the application secret. Refused when ``DEBUG`` is false (Req 1.5).
DEV_SECRET = "dev-insecure-secret-change-me"  # noqa: S105

#: Hosts that must never be used for the Object_Store outside debug mode (Req 18.13).
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "emulator"})

_LOG_LEVELS = frozenset({"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"})


class ConfigurationError(RuntimeError):
    """Startup configuration is missing or malformed. The message names each variable."""


def _env(name: str, **kwargs: object) -> object:
    """Declare a field that is read from the environment variable ``name``."""
    return Field(validation_alias=name, **kwargs)  # type: ignore[call-overload]


def _split_csv(value: object) -> object:
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return value


class Settings(BaseSettings):
    """Typed view of the process environment."""

    model_config = SettingsConfigDict(extra="ignore", case_sensitive=False, frozen=True)

    # Core services (Req 1.1)
    database_url: str = _env("DATABASE_URL", min_length=1)  # type: ignore[assignment]
    redis_url: str = _env("REDIS_URL", min_length=1)  # type: ignore[assignment]
    allowed_hosts: Annotated[list[str], NoDecode] = _env(  # type: ignore[assignment]
        "ALLOWED_HOSTS", default_factory=list
    )
    debug: bool = _env("DEBUG", default=False)  # type: ignore[assignment]
    secret_key: SecretStr = _env("SECRET_KEY", default=SecretStr(DEV_SECRET))  # type: ignore[assignment]
    log_level: str = _env("LOG_LEVEL", default="INFO")  # type: ignore[assignment]

    # Identity_Provider (Req 1.1, 3.7)
    token_issuer: str = _env("TOKEN_ISSUER", min_length=1)  # type: ignore[assignment]
    token_audience: str = _env("TOKEN_AUDIENCE", min_length=1)  # type: ignore[assignment]
    token_jwks_url: str = _env("TOKEN_JWKS_URL", min_length=1)  # type: ignore[assignment]
    token_subject_claim: str = _env("TOKEN_SUBJECT_CLAIM", default="sub", min_length=1)  # type: ignore[assignment]
    token_scope_claim: str = _env("TOKEN_SCOPE_CLAIM", default="scope", min_length=1)  # type: ignore[assignment]

    # Object_Store (Req 1.1, 4.6, 18.13)
    s3_internal_endpoint: str | None = _env("S3_INTERNAL_ENDPOINT", default=None)  # type: ignore[assignment]
    s3_public_endpoint: str | None = _env("S3_PUBLIC_ENDPOINT", default=None)  # type: ignore[assignment]
    s3_bucket: str = _env("S3_BUCKET", min_length=1)  # type: ignore[assignment]
    aws_ca_bundle: str | None = _env("AWS_CA_BUNDLE", default=None)  # type: ignore[assignment]
    presign_ttl_seconds: int = _env("PRESIGN_TTL_SECONDS", default=900, gt=0, le=604800)  # type: ignore[assignment]
    retention_days: int = _env("RETENTION_DAYS", default=30, gt=0)  # type: ignore[assignment]
    reference_retention_days: int = _env("REFERENCE_RETENTION_DAYS", default=365, gt=0)  # type: ignore[assignment]
    lifecycle_days: int = _env("LIFECYCLE_DAYS", default=30, gt=0)  # type: ignore[assignment]
    lifecycle_prefix: Annotated[list[str], NoDecode] = _env(  # type: ignore[assignment]
        "LIFECYCLE_PREFIX", default_factory=lambda: ["uploads/", "results/"]
    )

    # Safety caps (Req 1.8, 16)
    max_audio_bytes: int = _env("MAX_AUDIO_BYTES", default=100 * 1024 * 1024, gt=0)  # type: ignore[assignment]
    max_image_bytes: int = _env("MAX_IMAGE_BYTES", default=5 * 1024 * 1024, gt=0)  # type: ignore[assignment]
    max_image_dim: int = _env("MAX_IMAGE_DIM", default=512, gt=0)  # type: ignore[assignment]
    max_reference_image_bytes: int = _env(  # type: ignore[assignment]
        "MAX_REFERENCE_IMAGE_BYTES", default=25 * 1024 * 1024, gt=0
    )

    # Rate limits and jobs
    rate_limit_user_per_min: int = _env("RATE_LIMIT_USER_PER_MIN", default=60, gt=0)  # type: ignore[assignment]
    rate_limit_anon_per_min: int = _env("RATE_LIMIT_ANON_PER_MIN", default=60, gt=0)  # type: ignore[assignment]
    rate_limit_exempt_paths: Annotated[list[str], NoDecode] = _env(  # type: ignore[assignment]
        "RATE_LIMIT_EXEMPT_PATHS",
        default_factory=lambda: ["/health/live", "/health/ready"],
    )
    job_timeout_seconds: int = _env("JOB_TIMEOUT_SECONDS", default=900, gt=0)  # type: ignore[assignment]
    #: How often the reaper looks for Jobs stuck in ``started`` (Req 5.7, 5.11).
    reaper_interval_seconds: int = _env("REAPER_INTERVAL_SECONDS", default=60, gt=0)  # type: ignore[assignment]
    #: Time a SIGTERM gives in-flight tasks to finish before they are stopped (Req 2.9).
    shutdown_grace_seconds: int = _env("SHUTDOWN_GRACE_SECONDS", default=30, ge=0)  # type: ignore[assignment]
    #: Life of the encrypted Watermark_Key entry in Redis. It must outlast queue time plus retries.
    key_entry_ttl_seconds: int = _env("KEY_ENTRY_TTL_SECONDS", default=3600, gt=0)  # type: ignore[assignment]

    #: Robustness_Profile table, built from ``PROFILE_<NAME>_<FIELD>`` variables (Req 1.8).
    profiles: dict[str, RobustnessProfile] = Field(default_factory=dict, exclude=True)

    @field_validator("allowed_hosts", "lifecycle_prefix", "rate_limit_exempt_paths", mode="before")
    @classmethod
    def _csv(cls, value: object) -> object:
        return _split_csv(value)

    @field_validator("log_level")
    @classmethod
    def _log_level(cls, value: str) -> str:
        upper = value.strip().upper()
        if upper not in _LOG_LEVELS:
            raise ValueError(f"must be one of {', '.join(sorted(_LOG_LEVELS))}")
        return upper

    @field_validator("token_jwks_url", "token_issuer")
    @classmethod
    def _http_url(cls, value: str) -> str:
        if urlsplit(value).scheme not in {"http", "https"}:
            raise ValueError("must be an http(s) URL")
        return value

    @field_validator("redis_url")
    @classmethod
    def _redis_url(cls, value: str) -> str:
        if urlsplit(value).scheme not in {"redis", "rediss"}:
            raise ValueError("must be a redis:// or rediss:// URL")
        return value

    @field_validator("database_url")
    @classmethod
    def _database_url(cls, value: str) -> str:
        if "://" not in value:
            raise ValueError("must be a URL such as postgresql+psycopg://user@host/db")
        return value

    @model_validator(mode="after")
    def _cross_checks(self) -> Settings:
        problems: list[str] = []

        if not self.debug and self.secret_key.get_secret_value() == DEV_SECRET:
            problems.append("SECRET_KEY must not be the development default when DEBUG is false")

        for name, value in (
            ("S3_INTERNAL_ENDPOINT", self.s3_internal_endpoint),
            ("S3_PUBLIC_ENDPOINT", self.s3_public_endpoint),
        ):
            if not value:
                continue
            parts = urlsplit(value)
            if parts.scheme != "https" or not parts.hostname:
                problems.append(f"{name} must be an https URL")
            elif not self.debug and parts.hostname.lower() in _LOCAL_HOSTS:
                problems.append(f"{name} must not point at {parts.hostname} when DEBUG is false")

        if self.s3_internal_endpoint:
            bundle = self.aws_ca_bundle
            path = Path(bundle) if bundle else None
            if path is None or not path.is_file() or not os.access(path, os.R_OK):
                problems.append(
                    "AWS_CA_BUNDLE must be a readable file when S3_INTERNAL_ENDPOINT is set"
                )

        try:
            profiles = load_profiles(os.environ)
        except InvalidProfileConfig as exc:
            problems.append(str(exc))
        else:
            object.__setattr__(self, "profiles", profiles)

        if problems:
            raise ValueError("; ".join(problems))
        return self


def _format_error(exc: ValidationError) -> str:
    lines = []
    for err in exc.errors():
        loc = err["loc"]
        msg = err["msg"].removeprefix("Value error, ")
        if loc:
            what = "is required" if err["type"] == "missing" else msg
            lines.append(f"{'.'.join(str(p) for p in loc)}: {what}")
        else:
            lines.append(msg)
    return "Invalid configuration: " + " | ".join(lines)


def load_settings() -> Settings:
    """Build a fresh ``Settings`` from the environment, or raise ``ConfigurationError``."""
    try:
        return Settings()  # type: ignore[call-arg]
    except ValidationError as exc:
        raise ConfigurationError(_format_error(exc)) from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings. Call at startup so a bad value stops the process."""
    return load_settings()
