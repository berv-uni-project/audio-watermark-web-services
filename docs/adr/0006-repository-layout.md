# ADR-0006: Repository layout (Decision F)

Status: Accepted

## Context

Backend, infrastructure, mobile, and documentation need clear boundaries inside one repository.
ADR-0011 records why they share a repository. This ADR records the directory structure.

## Decision

```
/
  backend/     watermark_core/, api/, worker/, alembic/, tests/, emulator/, Dockerfiles,
               requirements-*.txt, compose files
  infra/       modules/, stack/, bootstrap/, envs/dev|staging|prod/
  mobile/      Flutter app
  docs/        architecture.md, adr/, openapi.yaml, runbooks and guides
  scripts/     helper scripts (OpenAPI export, infra test runner)
  .github/     workflows, dependabot.yml
  CODEOWNERS   one owner group per top-level directory
  Makefile     task runner
  README.md
```

`watermark_core/` imports only numpy, scipy, a Reed-Solomon library, and the standard library. The
API and the Worker import it and contain no copy of watermark logic. Sample audio moved under
`backend/tests/data/`.

## Alternatives considered

- Flat layout at the repository root, as the legacy project had. It mixes legacy and new code and
  has no place for infrastructure or mobile code.
- A `src/` layout per component. It adds depth without benefit at this size.

## Consequences

- Path-filtered CI workflows map one-to-one to the top-level directories.
- The legacy Django project stays in the tree until the cleanup task removes it.

Related requirements: 13, 17.
