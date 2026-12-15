"""Request and response models (Requirements 4.1, 7.2, 7.7, 8.13, 16.5, 16.11).

``EmbedRequest`` follows the design document. Job creation (task 7.14) uses it. Pydantic rejects
a bad field with HTTP 422, and ``api.errors.validation_error_handler`` shapes the body without
echoing any submitted value.
"""

from __future__ import annotations

# ruff sorts `api` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order
import uuid
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from api.models import JobMode, JobStatus, JobType, PayloadKind
from pydantic import (
    BaseModel,
    Discriminator,
    Field,
    SecretStr,
    Tag,
    field_validator,
    model_validator,
)
from watermark_core.profiles import DEFAULT_PROFILE_NAME, MAX_STRENGTH, MIN_STRENGTH
from watermark_core.types import ImageMode, PayloadType

#: Text Payload size limits in UTF-8 bytes (Requirement 7.2).
MIN_TEXT_BYTES = 1
MAX_TEXT_BYTES = 256

#: Shortest accepted Watermark_Key, in characters (Requirement 8.13).
MIN_KEY_LENGTH = 8

#: Longest storage key accepted from a client.
MAX_KEY_LENGTH = 1024

#: Longest audio duration a capacity request may state, in seconds.
MAX_DURATION_S = 86_400.0


def validate_text_bytes(value: str) -> str:
    """Return ``value`` if it is 1 to 256 bytes of valid UTF-8, else raise ``ValueError``."""
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise ValueError("text must be valid UTF-8") from None
    if not MIN_TEXT_BYTES <= size <= MAX_TEXT_BYTES:
        raise ValueError(
            f"text must be {MIN_TEXT_BYTES} to {MAX_TEXT_BYTES} bytes in UTF-8, got {size}"
        )
    return value


class EmbedRequest(BaseModel):
    """Body of an embed Job request."""

    # An unknown payload_type is rejected by the PayloadType enum with HTTP 422 (Requirement 7.8).
    job_type: Literal["embed"] = "embed"
    payload_type: PayloadType
    audio_key: str = Field(min_length=1, max_length=MAX_KEY_LENGTH)
    watermark_key: SecretStr = Field(min_length=MIN_KEY_LENGTH)
    profile: str = Field(default=DEFAULT_PROFILE_NAME, min_length=1, max_length=64)
    algorithm: str | None = Field(default=None, max_length=64)
    strength: float | None = Field(
        default=None, ge=MIN_STRENGTH, le=MAX_STRENGTH, allow_inf_nan=False
    )
    mode: Literal["embedded", "reference"] = "embedded"
    text: str | None = None
    image_key: str | None = Field(default=None, min_length=1, max_length=MAX_KEY_LENGTH)
    image_mode: ImageMode | None = None

    @field_validator("text")
    @classmethod
    def _text(cls, value: str | None) -> str | None:
        return None if value is None else validate_text_bytes(value)

    @model_validator(mode="after")
    def _payload_fields(self) -> Self:
        if self.payload_type is PayloadType.TEXT:
            if self.text is None:
                raise ValueError("text is required when payload_type is text")
        elif self.image_key is None:
            raise ValueError("image_key is required when payload_type is image or reference")
        if (
            self.payload_type is PayloadType.IMAGE
            and self.mode == "embedded"
            and self.image_mode is None
        ):
            raise ValueError("image_mode is required when payload_type is image")
        return self


class ExtractRequest(BaseModel):
    """Body of an extract Job request.

    ``payload_type`` is the type the caller expects. The Worker records the type it finds.
    ``image_size`` is the side of the image, which only ``dwt-legacy-v1`` needs.
    """

    job_type: Literal["extract"]
    payload_type: PayloadType
    audio_key: str = Field(min_length=1, max_length=MAX_KEY_LENGTH)
    watermark_key: SecretStr = Field(min_length=MIN_KEY_LENGTH)
    profile: str = Field(default=DEFAULT_PROFILE_NAME, min_length=1, max_length=64)
    algorithm: str | None = Field(default=None, max_length=64)
    image_size: int | None = Field(default=None, gt=0, le=4095)


def _job_type_tag(value: Any) -> str:
    """Pick the request model. A body without ``job_type`` is an embed request."""
    if isinstance(value, dict):
        return str(value.get("job_type", "embed"))
    return str(getattr(value, "job_type", "embed"))


CreateJobRequest = Annotated[
    Annotated[EmbedRequest, Tag("embed")] | Annotated[ExtractRequest, Tag("extract")],
    Discriminator(_job_type_tag),
]


class JobResponse(BaseModel):
    """A Job. The Watermark_Key and the storage keys are never part of it (Req 8.12)."""

    id: uuid.UUID
    job_type: JobType
    status: JobStatus
    status_url: str
    payload_type: PayloadKind
    mode: JobMode
    profile: str
    algorithm_id: str
    algorithm_version: int
    audio_format: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    required_bits: int | None = None
    capacity_bits: int | None = None
    fits: bool | None = None
    input_sha256: str | None = None
    output_sha256: str | None = None
    result: dict[str, Any] | None = None
    download_url: str | None = Field(
        default=None, description="Time-limited URL of the result file. Set when finished."
    )
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None


class JobListResponse(BaseModel):
    """One page of the caller's Jobs, newest first."""

    items: list[JobResponse]
    limit: int
    offset: int


class UploadKind(StrEnum):
    """What an upload holds. It selects the size cap and the key prefix."""

    AUDIO = "audio"
    IMAGE = "image"
    REFERENCE_IMAGE = "reference_image"


class UploadRequest(BaseModel):
    """Body of ``POST /uploads``."""

    kind: UploadKind
    size: int = Field(gt=0, description="Size of the file in bytes.")
    content_type: str | None = Field(
        default=None,
        max_length=255,
        pattern=r"^[A-Za-z0-9.+\-]+/[A-Za-z0-9.+\-]+(; ?[A-Za-z0-9=.+\-\"]+)?$",
    )
    filename: str | None = Field(default=None, max_length=255)


class UploadResponse(BaseModel):
    """A pre-signed PUT URL. The client must send ``headers`` unchanged with the PUT."""

    key: str
    upload_url: str
    method: Literal["PUT"] = "PUT"
    headers: dict[str, str]
    expires_in: int


class CapacityPayload(BaseModel):
    """Description of a Payload, without its data (Requirement 16.5)."""

    payload_type: PayloadType
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    image_mode: ImageMode | None = None
    byte_length: int | None = Field(default=None, description="UTF-8 length of a text Payload.")
    compressed_bytes: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _fields_for_type(self) -> Self:
        if self.payload_type is PayloadType.IMAGE:
            if self.width is None or self.height is None or self.image_mode is None:
                raise ValueError("width, height and image_mode are required for an image")
        elif self.payload_type is PayloadType.TEXT:
            if self.byte_length is None:
                raise ValueError("byte_length is required for text")
            if not MIN_TEXT_BYTES <= self.byte_length <= MAX_TEXT_BYTES:
                raise ValueError(
                    f"byte_length must be {MIN_TEXT_BYTES} to {MAX_TEXT_BYTES} for text"
                )
        return self


class CapacityRequest(BaseModel):
    """Body of ``POST /capacity``. Give the audio as a duration or as an uploaded storage key."""

    profile: str = Field(default=DEFAULT_PROFILE_NAME, min_length=1, max_length=64)
    audio_duration_s: float | None = Field(
        default=None, ge=0, le=MAX_DURATION_S, allow_inf_nan=False
    )
    audio_key: str | None = Field(default=None, min_length=1, max_length=MAX_KEY_LENGTH)
    sample_rate: int | None = Field(
        default=None, gt=0, description="Used with audio_duration_s to apply the slot limit."
    )
    payload: CapacityPayload

    @model_validator(mode="after")
    def _one_audio_source(self) -> Self:
        if (self.audio_duration_s is None) == (self.audio_key is None):
            raise ValueError("give exactly one of audio_duration_s and audio_key")
        if self.audio_key is not None and self.sample_rate is not None:
            raise ValueError("sample_rate cannot be combined with audio_key")
        return self


class CapacityResponse(BaseModel):
    """Capacity estimate (Requirement 16.5)."""

    profile: str
    duration_s: float
    capacity_bits: int
    required_bits: int
    fits: bool
    min_duration_s: float
