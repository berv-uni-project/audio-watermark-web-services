# ADR-0007: FastAPI, SQLAlchemy 2, Alembic, and Celery (Decision G)

Status: Accepted

## Context

The legacy project used Django, Django REST Framework, and the Django admin. The new platform needs
a typed API with generated OpenAPI, a small surface, and a separate home for CPU-bound work.

## Decision

| Concern | Choice |
|---|---|
| Web framework | FastAPI with Pydantic validation and generated OpenAPI |
| Database | PostgreSQL through SQLAlchemy 2 |
| Migrations | Alembic, starting from a new initial migration with no data migration |
| Background work | Celery on Redis for CPU-bound signal processing |
| Shared logic | Framework-free `watermark_core` package |
| Admin UI | None. The Django admin is not replaced |
| Lint | pylint (kept) plus ruff for format and lint (added) |

## Alternatives considered

- Keep Django and DRF: heavier, and the admin and ORM are not needed.
- Flask: no built-in validation or schema generation.

## Consequences

- `docs/openapi.yaml` is generated from the application. CI fails when the committed file differs,
  and the Flutter client is generated from it.
- Signal processing never runs in the request process.
- Django, DRF, and the Django admin are removed. Only this note remains (Requirement 17.11).

Related requirements: 13, 14, 17.
