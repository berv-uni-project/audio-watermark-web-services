## What and why

<!-- What does this change do, and why? Link the issue or the requirement number. -->

## Type of change

- [ ] feat (new behaviour)
- [ ] fix (defect)
- [ ] docs only
- [ ] refactor, test, build, ci, or chore
- [ ] infra (Terraform)

## How was it checked?

<!-- Paste the commands you ran and the result. See CONTRIBUTING.md. -->

- [ ] `backend/`: `python -m pytest`, `ruff format --check .`, `ruff check .`, `pylint watermark_core api worker`
- [ ] `infra/`: `make infra-test`
- [ ] `mobile/`: Flutter checks from `mobile/README.md`
- [ ] Legacy code (fix only): tests and pylint listed in `CONTRIBUTING.md`

## Documentation

**Did you update the documentation?**

- [ ] Yes. I updated: <!-- list the files, for example docs/algorithm.md, a runbook, README.md -->
- [ ] No, and none is needed because: <!-- one sentence -->

Update the docs when you change API behaviour (and run `make schema` so `docs/openapi.yaml` matches),
configuration or environment variables, the algorithm, header, capacity, or profiles, a limit, an
operational step, or a decision that an ADR records.

## Checklist

- [ ] The change is focused, and the commit messages follow `CONTRIBUTING.md`.
- [ ] No credentials, keys, tokens, bucket names, or customer data in the diff, the logs, or the tests.
- [ ] New or changed behaviour has a test.
- [ ] Links I added work (use repository-relative links for files in this repository).
- [ ] If I changed what an ADR records, I added or updated the ADR in `docs/adr/`.
