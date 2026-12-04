"""``DELETE /references/{id}``: the owner deletes a stored Reference_Mode image (Req 16.17)."""

from __future__ import annotations

# ruff sorts `api` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order
import uuid
from typing import Annotated

from api.auth import UserIdentity, get_current_user
from api.deps import get_db_session, get_storage
from api.errors import ErrorResponse
from api.references import delete_reference
from api.storage import Storage
from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

router = APIRouter(tags=["references"])


@router.delete(
    "/references/{reference_id}",
    status_code=204,
    response_class=Response,
    responses={404: {"model": ErrorResponse}},
)
def remove_reference(
    reference_id: uuid.UUID,
    user: Annotated[UserIdentity, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db_session)],
    storage: Annotated[Storage, Depends(get_storage)],
) -> Response:
    """Delete the stored image. Another owner's reference answers 404, like a missing one."""
    delete_reference(session, storage, user.sub, reference_id)
    return Response(status_code=204)
