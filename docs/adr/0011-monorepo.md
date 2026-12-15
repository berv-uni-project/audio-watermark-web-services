# ADR-0011: One monorepo for backend, infrastructure, mobile, and docs

Status: Accepted

## Context

The platform has four kinds of artefact: a Python backend, Terraform infrastructure, a Flutter app,
and documentation. A change to an API field touches the backend, the OpenAPI schema, the generated
Flutter client, and the docs together.

## Decision

Keep everything in one repository (directory structure in ADR-0006), with these rules:

- Path-filtered GitHub Actions workflows per top-level directory, plus an always-reporting `summary`
  check that is the only required status check on `main` (Requirement 14.2, 14.11).
- A `CODEOWNERS` file maps each top-level directory to its reviewers.
- A root `Makefile` is the task runner: `up`, `down`, `test`, `lint`, `schema`, `migrate`, `deploy`.
- Large audio samples are tracked with Git LFS (see the [size limits](../architecture.md#repository-size-and-git-lfs-limits)).
- The new Alembic history starts fresh. No data or schema history moves over from the old project.

## Alternatives considered

Separate repositories per concern give independent release cycles and permissions, but lose atomic
changes across API, client, and infrastructure, and need a way to keep the schema in sync.

## Consequences

- One review covers a cross-cutting change.
- CI must stay path-aware, or every change runs every workflow. The `summary` workflow mirrors the
  path filters and has to be updated when a filter changes.
- Clone size grows with samples and history, so the LFS and size rules matter.

Related requirements: 13, 14.
