# Contributing

Thank you for helping. This page states the rules for commits, branches, reviews, and lint. For the
project overview and setup, start with the [README](README.md). For design background, see the
[architecture](docs/architecture.md) and the [ADRs](docs/adr/README.md). To change the watermark
library, read the [developer guide](docs/developer-guide.md).

## Where to work

- New work goes in `backend/`, `infra/`, `mobile/`, `docs/`, and `scripts/`.
- The legacy application has been removed. Write all changes in the folders above.
- The migration is driven by the spec in `.kiro/specs/watermark-platform-modernisation/`. Read the
  requirement that your change touches before you change behaviour.

## Set up

Follow [README: Tests](README.md#tests) to create a Python 3.15 virtualenv in `backend/` and install
`requirements-lint.txt`, `requirements-core.txt`, `requirements-api.txt`, and
`requirements-worker.txt`. Always work inside the virtualenv. Run `git lfs install` once per clone,
because audio samples are stored in Git LFS ([size rules](docs/architecture.md#repository-size-and-git-lfs-limits)).

Never commit `.env` files, credentials, keys, or local artifacts (`.venv`, `.hypothesis/`,
`.pytest_cache/`, `.ruff_cache/`, Terraform state, `.terraform/`). No credential, token, or bucket
name belongs in source, a Dockerfile, a compose file, or documentation. Local development defaults are
allowed only in `backend/.env.example`.

## Branches

- Branch from an up-to-date `main`. Do not commit to `main` directly. It requires a pull request, one
  approval, and the `summary` check ([branch protection](docs/architecture.md#branch-protection)).
- Name the branch `<type>/<short-description>` in lower case with hyphens, for example
  `feat/capacity-endpoint` or `fix/reaper-timeout`. The types are the ones listed under Commits.
  Dependabot creates its own `dependabot/...` branches.
- Keep a branch short-lived and focused. One pull request should do one thing. Split an unrelated
  clean-up into its own pull request.

## Commits

Use Conventional Commit style: `<type>: <summary>`, with an optional scope, `feat(api): ...`.

| Type | Use for |
|---|---|
| `feat` | New behaviour |
| `fix` | A defect fix |
| `docs` | Documentation only |
| `test` | Tests only |
| `refactor` | A change that keeps behaviour |
| `build`, `ci`, `chore` | Tooling, workflows, dependencies |
| `infra` | Terraform |

- The summary is in the imperative mood, in lower case, under 72 characters, with no full stop.
- Explain **why** in the body when it is not obvious. Reference the requirement number or the issue.
- Do not mix formatting changes with logic changes in one commit.
- Write commit messages in English. Do not put secrets or customer data in a message.
- Do not rewrite history that others have pulled. Do not force-push a shared branch.

## Pull requests

1. Fill in the [pull request template](.github/pull_request_template.md). It asks whether you updated
   the docs. Answer it honestly: a change to API behaviour, configuration, a runbook step, the
   algorithm, or a limit needs a documentation change in the same pull request.
2. Keep the diff reviewable. If it is large, say in the description where to start reading.
3. Run the checks for the part you changed (below) and report the result in the description.
4. If you change the API, regenerate and commit `docs/openapi.yaml` with `make schema`. CI fails when
   the committed schema differs from the generated one.
5. If you change a decision that an ADR records, add or update the ADR in `docs/adr/`.
6. A pull request that changes `docs/` or `README.md` runs the link check. Fix broken links, and use
   repository-relative links for files in this repository.

## Reviews

- One approval is required. The code owners ([CODEOWNERS](CODEOWNERS)) review the paths they own.
- Reviewers check behaviour against the requirement, tests, error handling, security (input
  validation, ownership checks, no secrets in logs), and the documentation.
- The author answers every comment, and resolves threads when the change is made or the question is
  settled. The reviewer decides when a thread is resolved if they disagree.
- Do not merge your own pull request without an approval. Squash merge is the default, and the squash
  commit message follows the Commits rules above.
- Do not approve a change that you do not understand. Ask.

## Tests and lint

Run these before you push. Use the virtualenv.

### `backend/` (new code)

```bash
cd backend
python -m pytest -m "not slow"        # fast loop
python -m pytest                      # everything, including slow robustness tests
ruff format --check .
ruff check .
pylint watermark_core api worker
```

`make lint` runs the three lint commands, and `make test` runs the stack-backed test run that CI
uses. Rules in force: ruff line length 100 with rules `E,F,W,I,B,UP,S` (assertions are allowed in
tests), and pylint with the `pylint_pydantic` and `pylint_celery` plugins. New code must be clean under
both. Do not silence a warning without a short reason in a comment. Do not change `target-version` in
`pyproject.toml` unless that is the point of the pull request.

Tests use `pytest` and `hypothesis`. Write a unit test for specific examples and a property test for
rules that hold for all inputs. Do not mock the signal processing. A watermark test should embed and
extract real audio. Mark tests that take long with `@pytest.mark.slow`.

The Robustness_Suite smoke run is part of CI and fails the build when the default attack profile drops
below 95 percent recovery (`python -m watermark_core.robustness --smoke`).

### `infra/`

```bash
make infra-test        # terraform fmt, validate, and test for every module, no AWS credentials
```

A pull request that changes `infra/` also gets a plan summary comment from CI.

### `mobile/`

Flutter commands are in [mobile/README.md](mobile/README.md).

## Dependencies

Pin exact versions in `requirements*.txt` and in `backend/requirements-*.txt`, and keep the files
split by purpose (core, API, Worker, lint). Dependabot proposes updates. Review a bump like any other
change, and run the tests. Add a dependency to the core library only if it is unavoidable, because the
core must stay free of web, database, queue, and cloud packages.

## Security

- Report a vulnerability privately to the maintainers, not in a public issue.
- Do not paste a Watermark_Key, token, or password into an issue, a log, a test, or a commit.
- Treat every upload as hostile: bound sizes, validate inputs at the API, and check ownership.
- Scanning in CI is described in [security scanning](docs/security-scanning.md).

## Documentation

Documentation is part of the change. The index of the documents is in the
[README](README.md#links). Runbooks are in [docs/runbooks](docs/runbooks/README.md). When behaviour
that a document describes changes, update the document in the same pull request. State what was
measured and what was not. Do not invent numbers.
