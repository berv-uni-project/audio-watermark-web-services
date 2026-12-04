"""FastAPI dependencies that read the collaborators ``create_app`` stores on ``app.state``."""

from __future__ import annotations

# ruff sorts `api` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order
from collections.abc import Iterator

from api.settings import Settings
from api.storage import Storage, storage_from_settings
from fastapi import Request
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from watermark_core.formats import FormatRegistry


def get_app_settings(request: Request) -> Settings:
    """The application's settings."""
    return request.app.state.settings


def get_registry(request: Request) -> FormatRegistry:
    """The application's Format_Registry."""
    return request.app.state.registry


def get_db_session(request: Request) -> Iterator[Session]:
    """One database session per request. The engine is built on first use."""
    state = request.app.state
    factory = getattr(state, "session_factory", None)
    if factory is None:
        engine = create_engine(state.settings.database_url, pool_pre_ping=True)
        factory = state.session_factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as session:
        yield session


def get_storage(request: Request) -> Storage:
    """The application's storage. Built on first use when ``create_app`` was not given one."""
    state = request.app.state
    if state.storage is None:
        state.storage = storage_from_settings(state.settings)
    return state.storage
