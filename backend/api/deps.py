"""FastAPI dependencies that read the collaborators ``create_app`` stores on ``app.state``."""

from __future__ import annotations

from api.settings import Settings
from api.storage import Storage, storage_from_settings
from fastapi import Request
from watermark_core.formats import FormatRegistry


def get_app_settings(request: Request) -> Settings:
    """The application's settings."""
    return request.app.state.settings


def get_registry(request: Request) -> FormatRegistry:
    """The application's Format_Registry."""
    return request.app.state.registry


def get_storage(request: Request) -> Storage:
    """The application's storage. Built on first use when ``create_app`` was not given one."""
    state = request.app.state
    if state.storage is None:
        state.storage = storage_from_settings(state.settings)
    return state.storage
