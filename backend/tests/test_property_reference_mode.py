"""Property 23: Reference_Mode embeds only the Reference_ID and resolves to the stored image."""

import pytest
import sqlalchemy as sa
from api.models import Base
from api.references import create_reference, find_by_reference_id
from api.settings import load_settings
from api.storage import owner_prefix
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from test_app import ENV
from test_references import FakeStorage
from watermark_core.codec import Payload, decode, encode
from watermark_core.key_derivation import derive
from watermark_core.types import PayloadType, ReferenceId

_OWNERS = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-", min_size=1, max_size=12)
_NAMES = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=16)
_IMAGES = st.binary(min_size=1, max_size=2000)
_KEYS = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=16, max_size=40)


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {**ENV, "MAX_REFERENCE_IMAGE_BYTES": "5000"}.items():
        monkeypatch.setenv(name, value)


@pytest.fixture(scope="module")
def factory() -> sessionmaker[Session]:
    engine = sa.create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)


# Feature: watermark-platform-modernisation, Property 23: Reference_Mode embeds only the
# Reference_ID and resolves back to the stored image
# **Validates: Requirements 16.13**
@settings(max_examples=100, deadline=None)
@given(owner=_OWNERS, name=_NAMES, image=_IMAGES, key=_KEYS)
def test_reference_mode_embeds_only_id_and_resolves_to_image(
    factory: sessionmaker[Session], owner: str, name: str, image: bytes, key: str
) -> None:
    app_settings, storage = load_settings(), FakeStorage()
    image_key = f"{owner_prefix('references', owner)}{name}"
    storage.objects[image_key] = image

    with factory() as session:
        row = create_reference(session, storage, app_settings, owner, image_key)  # type: ignore[arg-type]

        keys = derive(key)
        bits = encode(Payload.reference(row.reference_id), keys)
        decoded = decode(bits, keys)

        # The embedded payload is a Reference_ID, not the image bytes.
        assert decoded.verified
        assert decoded.payload_type is PayloadType.REFERENCE
        assert isinstance(decoded.data, ReferenceId)
        assert decoded.data.value == row.reference_id
        assert 0 <= decoded.data.value < 2**64
        # The stream size is fixed by the 64-bit ID and does not depend on the image size.
        assert len(bits) == len(encode(Payload.reference(0), keys))
        # The stored object resolves back to exactly the submitted bytes.
        found = find_by_reference_id(session, decoded.data.value)
        assert found is not None and found.owner_id == owner
        assert storage.objects[found.image_key] == image
