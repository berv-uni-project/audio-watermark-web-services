# Security scanning

`.github/workflows/security.yml` runs on pushes to `main`, on pull requests, weekly (Saturday 02:30 UTC) and on demand. Dependabot configuration is in `.github/dependabot.yml`.

## Failure thresholds

| Check | Tool | Fails the job on |
|---|---|---|
| Dependency scan | pip-audit on `backend/requirements-*.txt` and the legacy root `requirements*.txt` | Any known vulnerability in a pinned package. The advisory data has no severity, so there is no lower bar. |
| Secret scan | TruffleHog (pull request commits, or full history on push and schedule) | Any verified or unverified secret. |
| Container image scan | Trivy on the API and Worker images, built from `backend/Dockerfile.api` and `backend/Dockerfile.worker` | HIGH or CRITICAL vulnerabilities that have a fix available. |
| CodeQL | Python and GitHub Actions workflows | Alerts with `security-severity` of 7.0 or more (high, critical). Lower alerts are uploaded to code scanning and do not block. |

To change the CodeQL bar, edit `CODEQL_FAIL_SCORE` in the workflow. To accept a false positive, dismiss the alert in code scanning, or add a justified entry to a `.trivyignore` file or a TruffleHog exclude list in the same pull request.

## Dependabot

Weekly updates for GitHub Actions (SHA pins), pip (`/backend` and the legacy root), Docker and Compose (root, `backend/`, `backend/emulator`, `backend/emulator/init`), pub (`/mobile`, active once `pubspec.yaml` exists) and Terraform (`infra/stack`, `infra/bootstrap`, every `infra/modules/*`).
