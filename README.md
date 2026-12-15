# Audio Watermark Web Services

A service that embeds a watermark (an image, a short text, or a reference to a stored image) in an
audio file and extracts it again. A keyed spread-spectrum algorithm with error correction and an
integrity tag does the work, so a recovered watermark is either verified, unverified, or not found.

The repository is moving from an older application to a new stack. New work goes in `backend/`,
`infra/`, `mobile/`, and `docs/`. The old code is still in the tree until it is removed (see
[ADR-0007](docs/adr/0007-fastapi-stack.md)).

## Architecture

- `backend/watermark_core`: framework-free watermark library (codec, embedder, extractor, capacity).
- `backend/api`: FastAPI service. Validates JWTs, signs S3 URLs, creates Jobs, enqueues work.
- `backend/worker`: Celery worker that runs embed and extract Jobs.
- PostgreSQL holds Job status. Redis is the broker, rate-limit store, and short-lived key store.
  S3 holds audio and results. Auth0 provides identity.
- `infra/`: Terraform for AWS (ECS Fargate, RDS, ElastiCache, S3, ALB). `mobile/`: Flutter app.

Diagrams and the embed and extract data flows are in [docs/architecture.md](docs/architecture.md).
Each design decision has an ADR in [docs/adr](docs/adr/README.md).

## Prerequisites

- GNU `make` and a POSIX shell (Git Bash or WSL on Windows).
- Docker with Compose, or Podman 6.x with a compose provider.
- Internet access. The local stack validates tokens against a real Auth0 Dev_Tenant, with no mock
  issuer, and the emulator image is built from a vendor package download.
- An Auth0 Dev_Tenant with an API (audience) and a mobile application. Ask the team for the values.
- Python 3.15 for running tests (below). Terraform or OpenTofu for deploys. Flutter for `mobile/`.

## Local quick start

```bash
cp backend/.env.example backend/.env   # 1. create your uncommitted settings
# 2. edit backend/.env: set POSTGRES_PASSWORD, SECRET_KEY and the AUTH0_* values
make up                                # 3. build and start the whole stack
curl http://127.0.0.1:8000/health/ready   # 4. expect HTTP 200
make down                              # 5. stop and remove the containers
```

`make up` creates the Emulator_State_Folder (`~/.aws/emulator/9297`), then starts PostgreSQL, Redis,
the emulator, the one-shot `init` and `migrate` steps, the API, and the Worker, in that order. If
`init` or `migrate` fails, the API and the Worker do not start. The API listens on
`127.0.0.1:8000`, and the schema is at `http://127.0.0.1:8000/openapi.json`.

Other targets: `make test`, `make lint`, `make schema`, `make migrate`, `make emulator-restart`.
Run `make emulator-restart` after the emulator restarts. It creates a new CA and new credentials on
every start, and the API and the Worker must pick them up.

Use Podman or the older Compose binary with `COMPOSE`:

```bash
make up COMPOSE="podman compose"
make up COMPOSE="docker-compose"
```

The development override (`backend/docker-compose.override.yml`) mounts the source and reloads on
change. Values already set in your shell win over `backend/.env`.

### Deploy `dev` to AWS

```bash
# 1. Create the state bucket once (local state):
terraform -chdir=infra/bootstrap init && terraform -chdir=infra/bootstrap apply \
  -var region=us-east-1 -var state_bucket_name=<unique-name> -var project=awws -var owner=<team>
# 2. Put the bucket name in infra/envs/*/backend.hcl and replace the placeholders in
#    infra/envs/dev/terraform.tfvars.
# 3. Export AWS credentials and AUTH0_CLIENT_ID / AUTH0_CLIENT_SECRET (Management API client).
make deploy ENV=dev                    # 4. create or update dev
# 5. Push the api and worker images to ECR (URLs in the `ecr_repository_urls` output), run step 4 again.
```

Remove it with `make destroy ENV=dev`. Details, `staging` and `prod`, and what stays in `prod` are in
[infra/README.md](infra/README.md). Set `TERRAFORM=tofu` to use OpenTofu.

### Podman on Windows

- Install Podman 6.x and a compose provider (`docker-compose`), then create and start a machine:
  `podman machine init` and `podman machine start`. Make sure `podman compose` works.
- Run `make` from Git Bash or WSL with `COMPOSE="podman compose"`.
- The Emulator_State_Folder must be inside a folder that the Podman machine shares. By default the
  machine shares `C:\Users`, so `%USERPROFILE%\.aws\emulator\9297` works. If you use another path,
  set `EMULATOR_STATE_DIR` in `backend/.env` to a path the machine can see.
- Containers run as uid 1000. If the emulator cannot write the state folder, fix the permissions of
  the folder inside the machine.
- Containers run as a non-root user and bind to ports above 1024, so rootless Podman works.

## Known local gaps

The Local_Emulator is not AWS. These gaps are accepted, and tests do not depend on them:

- **No CORS on pre-signed URLs.** Every pre-signed URL request combined with bucket CORS rules fails.
  A browser upload client against the emulator is out of scope. Only the native Flutter client is
  tested locally. The Init_Service applies no CORS rule.
- **No verified retention deletion.** The lifecycle rule is stored and new objects carry
  `x-amz-expiration`, but expired objects are not demonstrably deleted. Retention is checked
  through the Terraform lifecycle configuration.
- **No IAM or bucket policy enforcement.** The emulator never denies requests signed with its own
  keys. Least privilege is checked through IaC checks. Ownership checks by key prefix run in the
  API and are tested locally.
- **In-memory state.** Every emulator restart loses the bucket and the objects. `init` recreates
  the bucket on every start.

## Trust the emulator CA on a phone or simulator

The Mobile_App uploads and downloads through pre-signed URLs on `S3_PUBLIC_ENDPOINT`, served over
HTTPS with the emulator's certificate. A device only accepts it if it trusts the emulator CA.

1. Set `S3_PUBLIC_ENDPOINT` in `backend/.env` to a host name that resolves to your machine and that
   the emulator certificate covers, for example `https://<host-name>:9297`. Restart the stack.
2. Copy the CA file `~/.aws/emulator/<port>/ca.pem` to the device. On an Android emulator,
   `adb push ca.pem /sdcard/Download/`. On an iOS simulator, drag the file onto the simulator.
3. Install it. Android: Settings, Security, Encryption and credentials, Install a certificate, CA
   certificate. iOS: install the profile, then enable full trust in Settings, General, About,
   Certificate Trust Settings.
4. The emulator must be reachable from the device. The port is published on `127.0.0.1` only. Reaching
   it from a physical phone needs a deliberate port-forward or tunnel. That widens the exposure of
   an emulator that runs without authentication, so use a trusted network only and close the
   forward when you finish. The Android emulator reaches the host as `10.0.2.2`.

**Risk.** A CA that you install can vouch for any site. The emulator regenerates its CA on every
start, so you would repeat the steps after each restart and the old CA stays installed until you
remove it. Anyone who gets the CA private key from the state folder could intercept the device's
TLS traffic while the CA is trusted. Use a test device or simulator, keep the state folder private,
and remove each emulator CA from the device when you finish (Android: Settings, Security,
Encryption and credentials, User credentials. iOS: Settings, General, VPN and Device Management).
Android 7 and later apps trust user-installed CAs only if the app allows it, which may need a
debug-only network security configuration. Never install this CA on a device that holds personal
data.

## Tests

Use a virtualenv on Python 3.15 for `backend/`:

```powershell
cd backend
py -3.15 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-lint.txt -r requirements-core.txt -r requirements-api.txt -r requirements-worker.txt
```

On Linux or macOS use `python3.15 -m venv .venv && source .venv/bin/activate`. Then:

```bash
python -m pytest -m "not slow"   # fast loop, from backend/
python -m pytest                 # everything, including the slow robustness tests
make test                        # as CI does: starts postgres, redis, emulator, init, migrate, then pytest
make lint                        # ruff format --check, ruff check, pylint
make infra-test                  # terraform fmt, validate and test for every module, no AWS credentials
```

`make test` and `make lint` need the backend virtualenv to be active. Flutter checks are in
[mobile/README.md](mobile/README.md).

## Branch protection

`main` requires a pull request with one approval and the `summary` status check. Select only
`summary` as the required check. The setting and the reason are in
[docs/architecture.md](docs/architecture.md#branch-protection).

## Cost and repository limits

The monthly cost per Environment is in [docs/architecture.md](docs/architecture.md#cost-estimate).
Repository size and Git LFS rules are in
[docs/architecture.md](docs/architecture.md#repository-size-and-git-lfs-limits). Run
`git lfs install` once per clone so the audio samples download correctly.

## Links

- [Architecture and data flows](docs/architecture.md)
- [Architecture decision records](docs/adr/README.md)
- [OpenAPI schema](docs/openapi.yaml)
- [Runbooks](docs/runbooks/README.md): deploy, rollback, secret rotation, database restore, Worker
  scaling, failed Job diagnosis
- [Algorithm, header format, and ECC parameters](docs/algorithm.md)
- [Threat model](docs/threat-model.md)
- [Measured robustness and Net_Bit_Rate](docs/robustness.md)
- [Capacity table and Reference_Mode trade-offs](docs/capacity.md)
- [Reference_Mode notes](docs/reference-mode.md)
- [Audio formats and re-encoding](docs/formats.md)
- [Developer guide](docs/developer-guide.md): adding an audio format or an algorithm version
- [Contributing](CONTRIBUTING.md): commit, branch, review, and lint rules
- [Security scanning](docs/security-scanning.md)
- [Infrastructure](infra/README.md)
- [Mobile app](mobile/README.md)

## License

MIT. See [LICENSE](LICENSE).
