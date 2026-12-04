"""Error type and handlers shared by the routes (Requirements 7.7, 8.13, 9.5, 16.11, 16.12).

Every error body has ``code`` and ``message``. The request validation handler lists the failing
fields but never echoes the submitted values, so a rejected ``watermark_key`` is not sent back
(Requirement 8.12).
"""

from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


class ErrorResponse(BaseModel):
    """Error body of every 4xx and 5xx response the API builds itself."""

    code: str
    message: str


class FieldError(BaseModel):
    """One rejected request field."""

    field: str
    message: str


class ValidationErrorResponse(ErrorResponse):
    """Body of HTTP 422."""

    errors: list[FieldError] = []


class SupportedFormat(BaseModel):
    """One accepted audio format, as listed in a 415 body."""

    name: str
    extensions: list[str]
    mime_types: list[str]


class UnsupportedFormatResponse(ErrorResponse):
    """Body of HTTP 415. ``supported_formats`` lists what the platform accepts (Req 9.5)."""

    supported_formats: list[SupportedFormat]


class ApiError(Exception):
    """A request the API refuses. ``extra`` is merged into the JSON body."""

    def __init__(
        self, status_code: int, code: str, message: str, extra: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.extra = extra or {}


async def api_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    """FastAPI exception handler for ``ApiError``."""
    if not isinstance(exc, ApiError):
        raise exc
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": exc.code, "message": exc.message, **exc.extra},
    )


def _field_name(location: tuple[int | str, ...]) -> str:
    return ".".join(str(part) for part in location if part != "body")


async def validation_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    """HTTP 422 with the failing fields and their messages, and no submitted values."""
    if not isinstance(exc, RequestValidationError):
        raise exc
    errors = [
        {
            "field": _field_name(tuple(err["loc"])),
            "message": str(err["msg"]).removeprefix("Value error, "),
        }
        for err in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={
            "code": "validation_error",
            "message": "The request is not valid.",
            "errors": errors,
        },
    )
