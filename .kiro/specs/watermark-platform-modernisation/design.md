# Design Document

## Overview

This design rebuilds the Audio Watermark Web Services project on a new stack: FastAPI, SQLAlchemy 2, Alembic, Celery on Redis, Auth0, S3, and Terraform on AWS ECS Fargate. It also adds a Flutter client and a GitHub Actions monorepo. The project restarts from scratch with no data migration. The full requirement set is in `requirements.md`. This document follows its numbering.

The design rests on one decision: all watermark logic lives in a framework-free package, `watermark_core`. The API and the Worker are thin shells around it. This keeps the signal processing testable with pure functions, which is where property-based testing (PBT) pays off. Infrastructure, HTTP wiring, and the mobile app use example, smoke, and integration tests instead.

### Key design decisions

| Decision | Choice | Rationale |
|---|---|---|
| Core isolation | `watermark_core` imports only numpy, scipy, a Reed-Solomon library, and the standard library | Requirement 17.2 forbids web, DB, queue, and cloud imports. An import-lint test enforces it. |
| Default algorithm | Keyed spread-spectrum with ECC, sync pattern, and HMAC tag (`ss-v1`) | Blind extraction, keyed, resists compression (Decision D). |
| Legacy algorithm | Ported DWT additive scheme (`dwt-legacy-v1`), selectable, non-blind | Requirement 6.17, 6.19. |
| Job truth | PostgreSQL holds status; Celery result backend holds short-lived state only | Requirement 5.2, Decision E. |
| Worker reliability | `acks_late`, idempotent tasks, compare-and-set status transitions, visibility timeout above max Job duration | Requirements 5.11 to 5.15. |
| Files | Browser and mobile upload directly to S3 through pre-signed URLs | Large files stay out of the API process (Requirement 4). |
| Local object store | AWS Emulator (Local_Emulator) built from the vendor Linux package, with separate internal and public S3 endpoints | MinIO is archived. The same emulator setup runs locally and in CI (Requirement 18, "Local development environment"). |
| Token handling | The API verifies the JWT and passes only `job_id` and `owner_id` to Celery | Requirements 3.6, 17.9. |

### Research findings that inform the design

- **JWT validation.** Auth0 publishes signing keys at `https://<tenant>/.well-known/jwks.json`. Libraries such as PyJWT (`PyJWKClient`) cache keys and fetch again on an unknown `kid`. The design wraps this behind a configurable `TokenVerifier` so no Auth0 constant appears in code ([Auth0 docs on JWKS](https://auth0.com/docs/secure/tokens/json-web-tokens/json-web-key-sets)).
- **Celery with Redis.** Redis as a broker uses a visibility timeout. A task that is unacknowledged beyond that timeout is redelivered. With `acks_late` a task can therefore run more than once, so tasks must be idempotent ([Celery docs, Redis caveats](https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html)).
- **Spread-spectrum audio watermarking.** The scheme spreads each bit over many coefficients with a keyed pseudo-noise sequence and recovers it by correlation. Soft-decision combination of repeated copies and a synchronisation preamble handle cropping. Capacity is low, which matches the assumed 50 to 200 bits per second. The design treats these figures as hypotheses to be measured (Requirement 16.2).
- **Key derivation.** HKDF-SHA256 (RFC 5869) derives independent sub-keys for position selection, spreading, and the MAC from the Watermark_Key. A deterministic generator seeded from those bytes (for example NumPy `Generator(PCG64)` seeded from HKDF output, or an AES-CTR/ChaCha stream) gives the same sequence across platforms. The design uses HKDF output as the seed material for `PCG64`, whose stream NumPy documents as stable under a fixed bit generator.
- **Rate limiting.** A fixed-window counter in Redis (`INCR` plus `EXPIRE`) is atomic and cheap. The design uses it, with the window key `rl:<scope>:<id>:<minute>`.

Content was rephrased for compliance with licensing restrictions.

### Items for user confirmation

Two minor points are still undecided. This design gives a recommendation for each and does not treat either as settled.

1. **Unsupported payload type rejection (new, not in requirements).** Requirement 7.7 validates text Payloads, and 16.11 to 16.14 validate images, but nothing states the response for an unknown `payload_type` value. *Recommendation:* add one acceptance criterion: "IF an embed request names a Payload type other than `image`, `text`, or `reference`, THEN THE API SHALL reject it with HTTP 422." The design already rejects unknown values through the Pydantic enum, so the criterion costs no extra code. It is written into the design as a provisional behaviour (Component: `EmbedRequest`, Property 12) and needs your confirmation before the requirement is added.
2. **Health endpoints and the anonymous rate limit (conflict between Requirements 3.1 and 15.6).** Liveness and readiness are unauthenticated, so Requirement 15.6 would count them against the anonymous limit of 60 requests per minute per IP. Load balancer and ECS probes call them far more often and would trigger HTTP 429 and false restarts. *Recommendation:* exempt the liveness and readiness endpoints from rate limiting, and keep the OpenAPI schema endpoint limited. The design implements the exemption through a configurable path allow-list (`RATE_LIMIT_EXEMPT_PATHS`, default `/health/live,/health/ready`). It needs your confirmation before Requirement 15.6 is amended.

## Architecture

### Component diagram

```mermaid
flowchart LR
  subgraph Client
    MA[Flutter Mobile_App]
  end
  subgraph AWS
    ALB[Application Load Balancer]
    API[FastAPI API on ECS Fargate]
    WK[Celery Worker on ECS Fargate]
    PG[(RDS PostgreSQL)]
    RD[(ElastiCache Redis)]
    S3[(S3 Object_Store)]
    SM[Secrets Manager]
    CW[CloudWatch and SNS]
  end
  A0[Auth0]
  CORE[[watermark_core]]

  MA -- OIDC PKCE --> A0
  MA -- JWT --> ALB --> API
  MA -- pre-signed PUT/GET --> S3
  API -- JWKS --> A0
  API --> PG
  API --> RD
  API -- sign URLs, head object --> S3
  API -- enqueue job_id, owner_id --> RD
  RD --> WK
  WK --> PG
  WK --> S3
  API -. imports .-> CORE
  WK -. imports .-> CORE
  API --> CW
  WK --> CW
  SM -. env injection .-> API
  SM -. env injection .-> WK
```

### Embed Job data flow

```mermaid
sequenceDiagram
  participant M as Mobile_App
  participant A as API
  participant S as S3
  participant R as Redis
  participant W as Worker
  participant D as PostgreSQL
  M->>A: POST /uploads (kind, size)
  A-->>M: pre-signed PUT URL, storage key under user prefix
  M->>S: PUT audio and image
  M->>A: POST /capacity (profile, payload description)
  A-->>M: capacity, required bits, fits, min duration
  M->>A: POST /jobs (Idempotency-Key, keys, watermark key)
  A->>S: HEAD objects, size check
  A->>D: insert Job (queued) or return existing
  A->>R: enqueue(job_id, owner_id)
  A-->>M: 201 job id, status URL
  W->>R: receive task
  W->>D: CAS queued to started
  W->>S: get audio and payload
  W->>W: decode, capacity re-check, embed, encode
  W->>S: put result (deterministic key)
  W->>D: CAS started to finished, hashes
  M->>A: GET /jobs/{id}
  A-->>M: status, pre-signed download URL
```

### Extract Job data flow

The flow is the same up to the Worker. The Worker decodes the audio, calls the Extractor (which finds the header, selects the algorithm by header version, combines repeated copies, applies ECC, and checks the Integrity_Tag), and writes `payload_type`, `status` (`verified`, `unverified`, `not_found`), BER, and corrected-symbol count to the Job record. For a text Payload the text is stored in the result. For an image Payload the image is written to S3. For a `reference` Payload the Reference_ID is stored. The API returns a download URL for the stored image only when the status is `verified` (Requirement 16.15, 16.16).

### Repository layout

The layout follows Decision F: `backend/` (`watermark_core/`, `api/`, `worker/`, `alembic/`, `tests/`), `infra/` (`modules/`, `envs/<env>/`), `mobile/`, `docs/`, `scripts/`, `.github/`, a `Makefile`, and `README.md`.

## Components and Interfaces

### 1. `watermark_core` (framework-free)

```python
# types
class PayloadType(str, Enum): IMAGE="image"; TEXT="text"; REFERENCE="reference"
class ImageMode(str, Enum): BINARY="1bit"; PALETTE="palette"; GRAY8="gray8"
class ExtractStatus(str, Enum): VERIFIED="verified"; UNVERIFIED="unverified"; NOT_FOUND="not_found"

@dataclass(frozen=True)
class AudioBuffer:
    samples: np.ndarray        # shape (channels, frames), float64 in [-1, 1]
    sample_rate: int
    source: SourceParams       # bit depth, subtype, lossy flag; for re-encoding

@dataclass(frozen=True)
class ExtractResult:
    status: ExtractStatus
    payload_type: PayloadType | None
    payload: bytes | str | Image | ReferenceId | None
    ber_estimate: float | None
    corrected_symbols: int | None
```

| Component | Interface | Notes |
|---|---|---|
| `KeyDerivation` | `derive(watermark_key: str) -> DerivedKeys(seed, mac_key, sync_key)` | HKDF-SHA256, 128+ bit output (Req 6.2, 6.3). Never a char-code sum. |
| `PayloadCompressor` | `compress(image, mode) -> bytes`, `decompress(bytes) -> Image` | Lossless. Bit-packing for 1-bit, palette plus zlib for palette, filtered zlib for gray8 (Req 16.9, 16.10). |
| `WatermarkCodec` | `encode(payload: Payload, keys) -> bits`, `decode(bits, keys) -> Payload` | Header (magic, version, type, length, width, height, mode, checksum), body, HMAC tag, Reed-Solomon ECC (Req 6.10, 6.14). |
| `Embedder` / `Extractor` protocols | `embed(audio, bits, keys, profile) -> AudioBuffer`, `extract(audio, keys, original=None) -> ExtractResult` | One implementation per algorithm id and version. |
| `AlgorithmRegistry` | `get_embedder(id)`, `get_extractor(version)` | Default `ss-v1`. `dwt-legacy-v1` selectable. Optional `qim-v1` only if benchmarks justify it (Req 6.16 to 6.20). |
| `CapacityEstimator` | `capacity_bits(duration_s, profile, sample_rate=None) -> int`, `required_bits(payload_desc, profile) -> int`, `min_duration_s(payload_desc, profile, sample_rate=None) -> float`, `check(...) -> CapacityResult` | Capacity is `floor(duration * net_bit_rate) - overhead` (Req 16.3, 16.4). When `sample_rate` is given, the `ss-v1` physical slot count (`ss_v1_layout`) also limits capacity and the minimum duration, so the Embedder and the estimator report the same numbers (Req 6.9). The minimum duration is for one copy; extra copies (Req 8.9) are not required. |
| `RobustnessProfile` | frozen dataclass: `name, net_bit_rate, strength, spreading_factor, ecc_rate`, plus lossy-tolerant variant | At least three profiles (Req 16.1). Rates come from config and later from benchmarks. |
| `FormatRegistry` | `register(handler)`, `detect(bytes) -> handler`, `supported() -> list` | Detects by content (Req 9.3). |
| `AudioFormatHandler` | `detect(head: bytes) -> bool`, `decode(bytes) -> AudioBuffer`, `encode(AudioBuffer) -> bytes`, `lossy: bool` | WAV first (Req 9.2, 9.4). |
| Typed errors | `WatermarkError` base with `code` and `user_message`: `InsufficientCapacity`, `UnsupportedFormat`, `InvalidPayload`, `InvalidStrength`, `DecodeFailed` | Failures are raised, never returned as strings (Req 5.4). |

**Embedding scheme (`ss-v1`).** Audio is split into frames. Each frame is transformed (STFT or DWT, chosen by the benchmark), and a mid-frequency band is selected. For each encoded bit, a keyed pseudo-noise sequence of length `spreading_factor` is added to the selected coefficients, scaled by `strength` and clamped so SNR is at least 30 dB in the default profile (Req 6.7). A keyed synchronisation preamble starts each copy. The encoded bit sequence is repeated along the timeline while capacity remains (Req 8.9). The Extractor searches the preamble across offsets (Req 8.8), correlates each bit position to get soft values, sums soft values across copies, then runs ECC decode, header parse, and tag check. The same bit sequence goes into every channel (Req 6.5). Embedding is a pure function of its inputs, with no clock or random state, so output is byte-identical for equal inputs (Req 6.15).

**Status decision.** The Extractor reports `not_found` when no preamble correlation exceeds the threshold, or ECC and header checksum fail. It reports `unverified` when ECC and header succeed but the HMAC tag does not match. It reports `verified` only when the tag matches (Req 8.1 to 8.3). A wrong key changes the derived sync sequence, so the preamble search fails and the result is `not_found`.

### 2. API (FastAPI)

| Endpoint | Method | Auth | Purpose |
|---|---|---|---|
| `/health/live` | GET | none | Liveness (Req 2.1) |
| `/health/ready` | GET | none | DB, Redis, S3 reachable, else 503 (Req 2.2) |
| `/openapi.json` | GET | none | Schema (Req 3.1) |
| `/formats` | GET | JWT | Supported formats (Req 9.6) |
| `/uploads` | POST | JWT | Pre-signed upload URL (Req 4.1) |
| `/capacity` | POST | JWT | Capacity estimate (Req 16.5) |
| `/jobs` | POST | JWT | Create embed or extract Job; `Idempotency-Key` header (Req 5.8, 5.10) |
| `/jobs` | GET | JWT | List own Jobs |
| `/jobs/{id}` | GET | JWT | Status, result, download URL; 404 for other owners (Req 3.5) |
| `/references/{id}` | DELETE | JWT | Delete stored Reference_Mode image (Req 16.17) |

Internal modules:

- `settings.py`: Pydantic `BaseSettings`. Fails at startup with the variable name (Req 1.2). Refuses the development secret when debug is false (Req 1.5).
- `auth.py`: `TokenVerifier(issuer, audience, jwks_url, claim_names)` with a JWKS cache that refetches on unknown `kid` (Req 3.2, 3.7, 3.8). Returns `UserIdentity(sub)`. Maps all failures to 401 with a code such as `token_expired`.
- `ratelimit.py`: `RateLimiter.check(scope, identifier, limit, window) -> Decision`. Middleware picks scope `user` when a verified identity exists, otherwise `anon` keyed by client IP (Req 15.5, 15.6). Paths in `RATE_LIMIT_EXEMPT_PATHS` skip the check (recommendation, pending confirmation). Exceeding the limit returns 429 (Req 15.7).
- `storage.py`: the only module that uses boto3. `presign_put`, `presign_get`, `head`, `delete`, with a configurable endpoint (Req 4.6). It builds two clients from settings. The internal client uses `S3_INTERNAL_ENDPOINT` for `head`, `delete`, and every other call the API or Worker makes itself. The signing client uses `S3_PUBLIC_ENDPOINT` and is used only by `presign_put` and `presign_get` (Req 18.13, 18.14). Pre-signing is a local computation, so the signing client needs no network access to the public endpoint. When `S3_PUBLIC_ENDPOINT` is unset (AWS), both clients use the regional S3 endpoint. See "Local development environment".
- `jobs.py`: `create_job(request, user, idempotency_key)`, with the unique constraint `(owner_id, idempotency_key)` so a repeat returns the first Job.
- `logging.py`: JSON logger with a redaction filter for tokens, keys, and passwords (Req 2.4, 2.5). Middleware sets `X-Request-ID` (Req 15.4).
- `metrics.py`: request count, latency, error rate (Req 15.1).

**Request models (Pydantic).**

```python
class EmbedRequest(BaseModel):
    payload_type: PayloadType            # unknown values -> 422 (pending confirmation, see Overview)
    audio_key: str
    watermark_key: SecretStr = Field(min_length=8)   # Req 8.13
    profile: str = "standard"
    algorithm: str | None = None         # default ss-v1
    strength: float | None = None        # validated against documented range
    mode: Literal["embedded", "reference"] = "embedded"
    text: str | None = None              # 1..256 UTF-8 bytes
    image_key: str | None = None
    image_mode: ImageMode | None = None
```

### 3. Worker (Celery)

- Tasks `run_embed(job_id, owner_id)` and `run_extract(job_id, owner_id)`. Configuration: `task_acks_late=True`, `task_reject_on_worker_lost=True`, `broker_transport_options={"visibility_timeout": max_job_seconds + margin}` (Req 5.12, 5.14).
- Idempotency (Req 5.13, 5.15): the task starts with a compare-and-set `UPDATE jobs SET status='started' WHERE id=:id AND status='queued'`. If the Job is already `finished` or `failed`, the task exits without effect. The result object key is derived from `job_id` (`results/<owner>/<job_id>.<ext>`) so a re-run overwrites the same object, and the final transition `started -> finished` is also a compare-and-set that writes exactly once.
- Retry: `autoretry_for=(TransientError,)`, `max_retries=3`, exponential backoff (Req 5.6). Domain errors (`WatermarkError`) are not retried and set `failed` with the error code and safe message (Req 5.3). The full trace goes to the log (Req 5.5).
- Reaper: a periodic task marks Jobs in `started` longer than `job_timeout_seconds` as `failed` with code `timeout` (Req 5.7, 5.11).
- Health check: a script that pings the broker (Req 2.3).
- Graceful shutdown: handles SIGTERM with a warm shutdown and a configurable grace period (Req 2.9).

### 4. Infrastructure (Terraform, OpenTofu compatible)

Modules in `infra/modules/`: `network`, `ecr`, `rds`, `elasticache`, `s3`, `ecs_service`, `alb`, `secrets`, `iam`, `monitoring`, `autoscaling`, `auth0`. Each `infra/envs/<env>/` has a `terraform.tfvars` and a backend block pointing to an encrypted S3 bucket with state locking. A `validation` block on the Redis variables rejects a `prod` configuration without Multi-AZ and automatic failover (Req 10.21). Worker autoscaling uses a small scheduled Lambda or Worker-side publisher that writes the Redis queue length to a CloudWatch metric, and an Application Auto Scaling target-tracking policy on that metric (Req 10.13).

### 5. Mobile app (Flutter)

Layers: generated API client (from `docs/openapi.yaml`), repository layer with error mapping, state management (Riverpod or Bloc, to be chosen in an ADR), and screens (sign-in, pick, capacity, progress, result, history). Auth uses `flutter_appauth` with PKCE and `flutter_secure_storage`. Flavours `dev`, `staging`, `prod` supply base URL and Auth0 settings at build time.

### 6. CI

Path-filtered workflows `backend.yml`, `infra.yml`, `mobile.yml`, `docs.yml`, `security.yml`, and an always-running `summary` job as the required check. Actions are pinned to commit SHAs, and each workflow sets minimal `permissions`. AWS access uses GitHub OIDC.

## Data Models

### PostgreSQL

```mermaid
erDiagram
  JOBS {
    uuid id PK
    string owner_id
    string idempotency_key
    enum job_type
    enum payload_type
    string algorithm_id
    int algorithm_version
    string profile
    enum mode
    string audio_format
    enum status
    string error_code
    string error_message
    string input_audio_key
    string payload_key
    string result_key
    string input_sha256
    string output_sha256
    int required_bits
    int capacity_bits
    json result_meta
    timestamptz created_at
    timestamptz started_at
    timestamptz completed_at
  }
  REFERENCES {
    uuid id PK
    bigint reference_id
    string owner_id
    string image_key
    timestamptz created_at
    timestamptz expires_at
  }
  JOBS }o--o| REFERENCES : links
```

- `jobs`: unique `(owner_id, idempotency_key)`; index `(owner_id, created_at desc)`; index `(status, started_at)` for the reaper. `status` is one of `queued`, `started`, `finished`, `failed`. `result_meta` holds `extract_status`, `ber_estimate`, `corrected_symbols`, text result, and Reference_ID. It never holds the Watermark_Key.
- `references`: unique `reference_id` (64-bit random). Used by Reference_Mode.
- The Watermark_Key is not stored. It travels from the API to the Worker through a short-lived encrypted Redis entry keyed by `job_id` with a TTL, so the Celery task still receives only identifiers. The entry is deleted on a final Job state. *Design note:* this satisfies Requirements 3.6, 8.12, and 17.9 together. A Watermark_Key is needed at processing time, and none of those requirements allows storing it in PostgreSQL or logs.

### Binary payload layout (`ss-v1`)

| Field | Size | Notes |
|---|---|---|
| Magic | 16 bits | Constant |
| Algorithm version | 8 bits | Selects the extractor |
| Payload type | 4 bits | image, text, reference |
| Payload length | 24 bits | Bytes after compression |
| Image width, height | 2 x 12 bits | Zero for non-image |
| Image mode | 4 bits | |
| Header checksum | 16 bits | CRC-16 over the header |
| Body | variable | Compressed image, UTF-8 text, or 64-bit Reference_ID |
| Integrity_Tag | 64 bits | Truncated HMAC-SHA256 over header and body |

Header and body are Reed-Solomon coded. The header uses a stronger rate. Capacity overhead in `CapacityEstimator` counts header, tag, and ECC expansion. Image width and height fields hold up to 4095, which exceeds the default 512 cap and the Reference_Mode cap does not use them.

### Configuration (environment variables)

Database URL, Redis URL, allowed hosts, debug flag, application secret, Auth0 issuer, audience, JWKS URL, claim names, S3 bucket, log level, `MAX_AUDIO_BYTES` (100 MB), `MAX_IMAGE_BYTES` (5 MB), `MAX_IMAGE_DIM` (512), `MAX_REFERENCE_IMAGE_BYTES` (25 MB), presign TTL (15 min), retention days, `JOB_TIMEOUT_SECONDS`, `RATE_LIMIT_USER_PER_MIN` (60), `RATE_LIMIT_ANON_PER_MIN` (60), `RATE_LIMIT_EXEMPT_PATHS`, and the profile table (Req 1.8).

Storage and local-development variables (Req 4.6, 18.8, 18.13, 18.15, 18.16). All are listed in `.env.example` with a safe local value or a placeholder.

| Variable | Used by | Purpose | Local value | AWS value |
|---|---|---|---|---|
| `S3_INTERNAL_ENDPOINT` | API, Worker, Init_Service | Endpoint for the service's own S3 calls (Req 18.13, 18.14) | `https://emulator:<port>` (compose network name) | unset (regional S3) |
| `S3_PUBLIC_ENDPOINT` | API | Endpoint used only when signing pre-signed URLs for clients (Req 18.14) | `https://<host-lan-ip-or-name>:<port>` reachable from host, phone, or simulator | unset |
| `S3_BUCKET` | API, Worker, Init_Service | Bucket name (no hard-coded name, Req 1.3) | placeholder in `.env.example` | from IaC through ECS env |
| `AWS_CA_BUNDLE` | API, Worker, Init_Service, tests | Path to the emulator CA inside the container, under the read-only Emulator_State_Folder mount (Req 18.8) | `/emulator-state/ca.pem` (file name confirmed by the emulator release at build) | unset |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | API, Worker, Init_Service | Emulator credentials read from the Emulator_State_Folder (see below), not committed (Req 18.9) | read at container start | ECS task role (no keys) |
| `EMULATOR_STATE_DIR` | compose | Host path of `~/.aws/emulator/<port>/` that is mounted read-only | `${HOME}/.aws/emulator/<port>` | not used |
| `EMULATOR_PORT` | compose | Host and container port of the emulator, published on `127.0.0.1` only (Req 18.6) | fixed value in `.env.example` | not used |
| `EMULATOR_TELEMETRY` | emulator container, CI | Must be `off` (Req 18.10) | `off` | not used |
| `EMULATOR_AUTH` | emulator container | Emulator auth mode (`-a off` with static test keys is allowed only with loopback binding, Req 18.7) | `off` | not used |
| `LIFECYCLE_DAYS`, `LIFECYCLE_PREFIX` | Init_Service | Expiration rule parameters (Req 4.9, 18.11) | `30`, `uploads/` and `results/` | set by IaC |
| `AUTH0_ISSUER`, `AUTH0_AUDIENCE`, `AUTH0_JWKS_URL`, `AUTH0_CLIENT_ID`, `AUTH0_CLIENT_SECRET` (if used) | API, Mobile_App build | Dev_Tenant settings read from an uncommitted `.env` (Req 18.15, 18.16). In code they are the generic names `TOKEN_ISSUER`, `TOKEN_AUDIENCE`, `TOKEN_JWKS_URL` (Req 3.7); the `AUTH0_*` names exist only in `.env.example` and compose mapping | placeholders | Secrets Manager |

The Settings_Loader validates that `S3_INTERNAL_ENDPOINT` and `S3_PUBLIC_ENDPOINT` are both `https` URLs when either is set, and that `AWS_CA_BUNDLE` points to a readable file when `S3_INTERNAL_ENDPOINT` is set. A failure names the variable (Req 1.2). When `DEBUG` is false and the endpoint host is `localhost`, `127.0.0.1`, or `emulator`, the loader refuses to start so a production deployment cannot point at an emulator.

## Local development environment

This section implements Requirement 18. It covers only the developer machine and CI. It does not change the AWS design.

### Design decisions

| Decision | Choice | Rationale |
|---|---|---|
| Local S3 | The Local_Emulator (AWS Emulator, latest release, built from the vendor Linux package) | MinIO Community Edition is archived and publishes no images (Decision J). |
| Image source | A Dockerfile in `backend/emulator/Dockerfile` downloads and installs the latest release package and does not pin a version (Req 18.4, 18.5) | No prebuilt image exists. Not pinning is a stated requirement, so builds can change. A failing emulator build is the signal to adjust. |
| Local identity | A real, shared Auth0 Dev_Tenant over the internet; no mock issuer (Req 18.17, 18.18) | One code path for token verification, and the same configuration-driven `TokenVerifier` as production. |
| Runtime | Compose files that run under Podman 6.x and Docker (Req 18.3) | Developers on Windows use a Podman machine with the docker-compose provider. |
| Same images | API and Worker images are the production images. Local and CI differ only in environment values and mounts (Req 18.20) | The only local-only code is the Dockerfile and entry script of the emulator and the Init_Service. |

### Compose service topology

| Service | Image or build | Role | Health check | Depends on |
|---|---|---|---|---|
| `postgres` | pinned `postgres` tag | Database | `pg_isready` | none |
| `redis` | pinned `redis` tag | Broker, result backend, rate limit; single node, no persistence (Req 10.20) | `redis-cli ping` | none |
| `emulator` | build `backend/emulator/Dockerfile` | Local_Emulator on HTTPS; writes CA and credentials to its state folder | TLS `HeadBucket` or the emulator's own ready probe, using the CA | none |
| `init` | `backend/emulator/init` (small image with the AWS CLI or a Python boto3 script) | One-shot Init_Service (Req 18.11, 18.25) | exit code | `emulator` healthy |
| `migrate` | the API image, command `alembic upgrade head` | One-shot migration step (Req 2.8) | exit code | `postgres` healthy |
| `api` | the API image | FastAPI on a published port | `GET /health/live`, with `/health/ready` as the readiness probe | `postgres` healthy, `redis` healthy, `init` completed successfully, `migrate` completed successfully |
| `worker` | the Worker image | Celery on queue `default` | Celery ping script (Req 2.3) | same as `api` |

All dependencies use `depends_on` with `condition: service_healthy` or `condition: service_completed_successfully`. If `init` or `migrate` exits non-zero, `api` and `worker` do not start (Req 18.12, 2.6). The file has no `version` key and no `links` key (Req 2.10).

```mermaid
flowchart LR
  subgraph Host["Developer machine (Podman machine or Docker)"]
    DEV[make up]
    ST[("Emulator_State_Folder<br/>~/.aws/emulator/PORT/<br/>CA + credentials")]
    ENVF[".env (uncommitted)<br/>Dev_Tenant settings"]
    PH["Phone / simulator<br/>Mobile_App"]
  end
  subgraph Compose["Compose network"]
    PG[(postgres)]
    RD[(redis)]
    EM["emulator<br/>(Dockerfile, vendor Linux package)"]
    INIT["init (one-shot)<br/>bucket + lifecycle rule"]
    MIG["migrate (one-shot)<br/>alembic upgrade head"]
    API[api]
    WK[worker]
  end
  A0["Auth0 Dev_Tenant<br/>(internet)"]

  DEV --> Compose
  ENVF -. env_file .-> API
  EM -- writes --> ST
  ST -. read-only mount, AWS_CA_BUNDLE .-> INIT
  ST -. read-only mount, AWS_CA_BUNDLE .-> API
  ST -. read-only mount, AWS_CA_BUNDLE .-> WK
  EM -- healthy --> INIT
  PG -- healthy --> MIG
  INIT -- completed --> API
  MIG -- completed --> API
  INIT -- completed --> WK
  MIG -- completed --> WK
  RD -- healthy --> API
  RD -- healthy --> WK
  PG -- healthy --> API
  API -- "S3_INTERNAL_ENDPOINT (emulator:PORT)" --> EM
  WK -- "S3_INTERNAL_ENDPOINT" --> EM
  API -- JWKS --> A0
  PH -- "pre-signed URL on S3_PUBLIC_ENDPOINT (127.0.0.1:PORT or LAN name)" --> EM
  PH -- API calls --> API
```

### Dev compose override

`docker-compose.override.yml` (loaded automatically by `make up`) adds, for `api` and `worker` only: a bind mount of `backend/` over the source path, `--reload` for the API (uvicorn) and a restart watcher for the Worker (watchfiles or `celery` with a small reload wrapper), and `DEBUG=true` with the development secret allowed (Req 1.5, 18.2). CI starts the stack with `docker-compose.yml` only, plus `docker-compose.ci.yml` for the port and cache settings. The override changes mounts and commands, never images (Req 18.20).

### Podman and Docker compatibility

- Compose files use only the current Compose specification keys that both `docker compose` and the Podman docker-compose provider support. No `network_mode: host`, no Docker-socket mounts, and no `privileged` use.
- Bind mounts of the Emulator_State_Folder use the `:ro,z` suffix form on Linux (the `z` label is ignored where SELinux is off). On Windows with a Podman machine, the folder is shared into the machine through the machine's home mount, and `make` targets compute the path from `${HOME}` or `%USERPROFILE%`. The README records these steps (Req 18.21).
- Containers run as a non-root user and bind to ports above 1024, which works for rootless Podman (Req 2.7).
- The `make` targets call `$(COMPOSE)` where `COMPOSE` defaults to `docker compose` and can be set to `podman compose` or `docker-compose`.

### Emulator state folder, CA, and `AWS_CA_BUNDLE`

The Local_Emulator generates a new CA and new credentials on every start and writes them to `~/.aws/emulator/<port>/` (the Emulator_State_Folder). Because the folder lives on the host, the compose file mounts it into the `emulator` container as the write location and into `init`, `api`, `worker`, and the test runner as a read-only mount (Req 18.8). Each consumer sets `AWS_CA_BUNDLE` to the CA file in that mount. A small entry script in each consumer image (used only when `S3_INTERNAL_ENDPOINT` is set) exports `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` from the folder's credential file, so no key appears in `.env`, compose, or Git. `.gitignore` excludes `.aws/`, `emulator-state/`, and `*.pem` (Req 18.9). Because credentials and CA change on every start, a restart of the emulator requires a restart of `api` and `worker`. `make up` always starts the whole stack in order, and `make emulator-restart` recreates the dependents.

### Network exposure

Compose publishes the emulator as `127.0.0.1:${EMULATOR_PORT}:${EMULATOR_PORT}` and never as `0.0.0.0` or a bare port (Req 18.6). The emulator runs with `-a off` and static test keys only because of this loopback binding (Req 18.7). A test parses the resolved compose config and fails if the published host IP of `emulator` is not `127.0.0.1`. `EMULATOR_TELEMETRY=off` is set in the `emulator` service and in the CI workflow environment (Req 18.10). A phone or simulator that must reach the emulator uses the Public_Storage_Endpoint on a host name that resolves to the developer machine. That use needs a deliberate, documented port-forward or tunnel, and the README states that it widens the exposure (Req 18.23).

### Internal versus public storage endpoint

Inside the compose network the API and Worker reach the emulator at `https://emulator:<port>`. A phone, simulator, or host tool cannot resolve `emulator`, and a pre-signed URL embeds the host that signed it. Therefore:

1. `storage.py` creates one boto3 client with `endpoint_url=S3_INTERNAL_ENDPOINT` for `head`, `delete`, lifecycle, readiness checks, and Worker transfers.
2. It creates a second client, used only by `presign_put` and `presign_get`, with `endpoint_url=S3_PUBLIC_ENDPOINT`. Both use path-style addressing locally, so the signed host is the endpoint host and no bucket subdomain is needed.
3. The result of `presign_*` is `{url, expires_at}`, and the URL host and port equal those of `S3_PUBLIC_ENDPOINT`. All other S3 traffic uses the internal host.
4. `/health/ready` checks the S3 dependency through the internal client.

The Worker uses the internal client for all reads and writes because it never signs URLs. The Mobile_App receives only URLs on the public endpoint, and the TLS certificate it sees must be signed by the emulator CA, which it must trust (see "Known local gaps").

### Init_Service

A short script run by the `init` container after the emulator is healthy:

1. Wait for `HeadBucket` or the emulator ready probe, with a bounded retry.
2. `CreateBucket` if the bucket does not exist. A "bucket already owned by you" response counts as success.
3. `PutBucketLifecycleConfiguration` with one Expiration rule: `Filter.Prefix` = `LIFECYCLE_PREFIX`, `Expiration.Days` = `LIFECYCLE_DAYS`, `Status=Enabled`. The rule has a Days value and a Prefix filter, because the emulator needs both (Req 18.11). The call replaces the full configuration, so repeats do not append.
4. Read the rule back with `GetBucketLifecycleConfiguration` and check that it equals the requested one.
5. Put a probe object under the prefix, `HeadObject` it, and check that `x-amz-expiration` is present, then delete the probe (Req 18.25).
6. Exit 0 on success. Any failed step exits non-zero with a message that names the step, which keeps `api` and `worker` from starting (Req 18.12).

Because the emulator keeps state in memory only, every emulator start loses buckets and objects, and `init` must run on every `make up`. The script is idempotent: running it any number of times against the same emulator leaves the bucket, the one lifecycle rule, and the objects outside the probe unchanged.

### Auth0 Dev_Tenant configuration

- The Dev_Tenant is a real Auth0 tenant shared by the team and by CI. `.env.example` lists `AUTH0_ISSUER`, `AUTH0_AUDIENCE`, `AUTH0_JWKS_URL`, and the Mobile_App client ID and callback settings as placeholders. Each developer copies it to `.env`, which `.gitignore` excludes (Req 1.7, 18.16).
- Compose passes `.env` to `api` only through `env_file`. The Worker needs no Auth0 values because it never sees a token (Req 3.6).
- The `TokenVerifier` receives the same generic settings as in AWS (Req 3.7, 18.17). The Local_Stack therefore needs internet access, and the README states that (Req 18.18).
- Auth0 resources for the Dev_Tenant come from the `auth0` Terraform module or the documented script (Req 3.9). CI stores the Dev_Tenant values as GitHub environment secrets and variables.
- Integration tests that need a token request one from the Dev_Tenant through a machine-to-machine client whose credentials come from the environment. Tests that cover token verification logic use locally generated key pairs and a fake JWKS (Property 28, 29) and do not need the tenant.

### Make targets

| Target | Action |
|---|---|
| `make up` | Build images, start the full Local_Stack in dependency order, wait for `api` healthy (Req 18.1) |
| `make down` | Stop and remove containers and networks; the Emulator_State_Folder stays on the host |
| `make emulator-restart` | Recreate `emulator`, then `init`, `api`, `worker`, so that new credentials and CA are used |
| `make test` | Start `postgres`, `redis`, `emulator`, `init`, `migrate` with the same compose files, then run `pytest`, as in CI (Req 18.19) |
| `make lint` | `ruff format --check`, `ruff check`, pylint (Req 17.13, 17.14) |
| `make schema` | Regenerate `docs/openapi.yaml` and the Flutter client |
| `make migrate` | Run `alembic upgrade head` through the `migrate` service |
| `make deploy ENV=dev` | Run the documented Terraform deploy for the Environment (Req 10.14) |

### Startup ordering and health

```mermaid
sequenceDiagram
  participant M as make up
  participant E as emulator
  participant I as init
  participant P as postgres
  participant G as migrate
  participant R as redis
  participant A as api
  participant W as worker
  M->>P: start
  M->>R: start
  M->>E: start (writes CA + credentials to state folder)
  P-->>G: healthy
  G->>P: alembic upgrade head
  E-->>I: healthy
  I->>E: bucket, lifecycle rule, probe object
  I-->>A: completed successfully
  G-->>A: completed successfully
  R-->>A: healthy
  A->>A: start, /health/ready returns 200
  I-->>W: completed successfully
  G-->>W: completed successfully
  W->>R: connect, health check passes
```

### Known local gaps (design constraints)

These are properties of the Local_Emulator and must be treated as constraints, not defects to work around in application code. The README lists them (Req 18.21).

| Gap | Constraint on the design |
|---|---|
| Pre-signed URL requests combined with bucket CORS rules fail | Browser upload clients against the emulator are out of scope (Req 18.22). Only the Flutter native client is tested locally, and no CORS rule is applied by the Init_Service. CORS settings, if ever needed, are tested only in AWS. |
| Expired objects are not demonstrably deleted | Local tests assert only that the lifecycle rule is stored and that `x-amz-expiration` is stamped on new objects (Req 18.25). Retention deletion (Req 4.9) is covered by IaC checks on the Terraform lifecycle configuration (Req 18.24). |
| No IAM or bucket-policy enforcement; the emulator never denies requests signed with its own keys | Least privilege (Req 10.7) is covered by IaC checks (policy lint and plan assertions), not local tests. Ownership checks by key prefix (Req 4.3, 4.4) run in the API and so are testable locally. |
| State is in memory only | Every emulator restart loses the bucket and objects. `init` runs on every start, local tests create their own objects, and no local workflow depends on data surviving a restart. |
| The CA and credentials are regenerated on every start | Containers read them from the read-only state folder and restart after an emulator restart. A phone or simulator must trust the CA of the current run, which is fragile. The developer guide documents the trust steps and warns that installing a CA on a device has security cost, so the CA must be removed after testing (Req 18.23). |

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

The prework above classified each acceptance criterion. After prework, a reflection pass removed redundancy: several criteria describing the same round-trip (6.10, 6.11, 6.13, 6.14, 6.16) collapsed into Properties 1 and 2; the two size-cap criteria (4.5, 16.12) collapsed into Property 14; format preservation (6.6, 9.4) collapsed into Property 5; and the capacity-arithmetic and capacity-rejection criteria (16.3, 16.4, 16.7) collapsed into Property 13. Properties 7.2 and 7.7 (text length/UTF-8 validation) are one property with two assertions.

### Property 1: Watermark codec round trip

For any valid Payload (image, text, or reference id) and any Watermark_Key, `decode(encode(payload, key), key)` equals `payload`.

**Validates: Requirements 6.14**

### Property 2: Embed-extract round trip across algorithms

For any registered algorithm identifier, any valid Payload that fits the audio's capacity, any Watermark_Key, and any supported audio buffer, embedding the Payload with that algorithm and then extracting it without modification (supplying the original audio and image size when the algorithm is non-blind) SHALL recover a Payload identical to the input after reduction to the selected image mode, with extraction status `verified`, and the extractor dispatch SHALL be driven only by the algorithm identifier recorded in the header (or, for the non-blind legacy algorithm, the algorithm named in the request).

**Validates: Requirements 6.10, 6.11, 6.13, 6.16, 6.17, 6.19**

### Property 3: Embedding is deterministic

For any valid audio buffer, Payload, Watermark_Key, and Robustness_Profile, embedding the same inputs twice SHALL produce byte-identical output.

**Validates: Requirements 6.15**

### Property 4: Key derivation is deterministic and not a character-code sum

For any Watermark_Key string, deriving sub-keys twice from the same string SHALL yield identical derived bytes, and the derived bytes SHALL NOT equal the sum of the input's character codes (nor any simple function with fewer than 128 bits of effective output).

**Validates: Requirements 6.2, 6.3**

### Property 5: Audio metadata is preserved

For any supported sample format (8/16/24/32-bit PCM, 32-bit float), sample rate, and channel count, and any Payload that fits, embedding SHALL preserve the sample rate, channel count, and bit depth of the input in the output audio.

**Validates: Requirements 6.6, 9.4**

### Property 6: Default profile meets the SNR floor

For any valid audio buffer and Payload embedded under the default Robustness_Profile, the signal-to-noise ratio between the original and watermarked audio SHALL be at least 30 dB.

**Validates: Requirements 6.7**

### Property 7: Strength validation matches the documented range

For any supplied strength value, the Embedder SHALL accept it if and only if it lies within the documented range, and SHALL raise a validation error otherwise.

**Validates: Requirements 6.8**

### Property 8: Insufficient capacity is reported consistently

For any Payload and audio duration where the Payload's required bits (after compression and encoding) exceed the audio's capacity under the chosen Robustness_Profile, embedding SHALL raise `insufficient_capacity` reporting a capacity-in-bits and a minimum-duration-in-seconds that both equal the values the Capacity_Estimator computes independently for the same inputs.

**Validates: Requirements 6.9**

### Property 9: Text payload length and encoding validation

For any candidate text Payload, the API SHALL accept it for embedding if and only if it is valid UTF-8 and its encoded length is between 1 and 256 bytes inclusive; otherwise it SHALL reject the request with HTTP 422.

**Validates: Requirements 7.2, 7.7**

### Property 10: Text round trip preserves non-ASCII content

For any valid text Payload, including strings containing non-ASCII Unicode characters, embedding then extracting without modification SHALL return the same text.

**Validates: Requirements 7.4**

### Property 11: Verification status reflects key correctness and tampering

For any Payload and Watermark_Key: (a) extracting with the correct key from unmodified watermarked audio SHALL report `verified`; (b) extracting with the correct key after the encoded body or Integrity_Tag has been altered SHALL report `unverified` and SHALL NOT report the altered Payload as verified; (c) extracting with an incorrect Watermark_Key SHALL report `not_found` and SHALL NOT return image or text noise as a recovered Payload. In all three cases the result SHALL include a BER estimate in `[0, 1]` and a non-negative corrected-symbol count.

**Validates: Requirements 8.1, 8.2, 8.3, 8.4**

### Property 12: Synchronisation search survives cropping and shifting

For any watermarked audio buffer and any crop or time-shift offset within the audio's margin, the Extractor SHALL locate the synchronisation pattern and recover the Payload with status `verified`.

**Validates: Requirements 8.8**

### Property 13: Repeated copies improve or preserve recovery

For any audio long enough to carry more than one copy of the encoded Payload, extraction using soft-decision combination across all embedded copies SHALL recover the Payload with status `verified` under injected noise at least as reliably as extraction from a single copy of the same encoded Payload under the same noise.

**Validates: Requirements 8.9**

### Property 14: Output hash matches the stored audio bytes

For any input and output audio byte content produced by a completed Job, the SHA-256 hash recorded on the Job SHALL equal the SHA-256 hash of those exact bytes.

**Validates: Requirements 8.11**

### Property 15: Watermark_Key never appears in observable output

For any Watermark_Key and any sequence of API requests, responses, and log lines produced while processing those requests, the raw Watermark_Key string SHALL NOT appear as a substring of any response body or log line.

**Validates: Requirements 8.12**

### Property 16: Watermark_Key minimum length is enforced

For any supplied Watermark_Key string, the API SHALL reject it with HTTP 422 if and only if its length is less than 8 characters (assuming it is otherwise well-formed).

**Validates: Requirements 8.13**

### Property 17: Format detection relies on content, not extension

For any registered audio format's valid file content, paired with any file extension (including a mismatched or missing one), the Format_Registry SHALL detect the correct handler from content alone.

**Validates: Requirements 9.3**

### Property 18: Unknown formats are rejected with the supported list

For any byte content that matches no registered Audio_Format_Handler signature, the API SHALL return HTTP 415 and a body listing the currently supported formats.

**Validates: Requirements 9.5**

### Property 19: Upload size caps are enforced per asset type

For any uploaded object and its applicable configured maximum size (audio: `MAX_AUDIO_BYTES`; image, embedded mode: `MAX_IMAGE_BYTES`; image, Reference_Mode: `MAX_REFERENCE_IMAGE_BYTES`), the API SHALL reject the object with HTTP 413 if and only if its size exceeds that maximum.

**Validates: Requirements 4.5, 16.12**

### Property 20: Image dimension cap is enforced

For any image width and height and the configured maximum dimension, the API SHALL reject the image with HTTP 422 if and only if the width or the height exceeds the maximum.

**Validates: Requirements 16.11**

### Property 21: Payload compressor round trip

For any image in a supported image mode (1-bit, palette up to 256 colours, or 8-bit greyscale), `decompress(compress(image))` equals `image`.

**Validates: Requirements 16.9, 16.10**

### Property 22: Capacity arithmetic is consistent end to end

For any audio duration, Robustness_Profile, and Payload description, the capacity estimate endpoint and the Job-creation check SHALL compute `capacity_bits` as `floor(duration * net_bit_rate) - overhead` and `required_bits` from the same Payload-description formula, and the Job SHALL be rejected with HTTP 422 and code `insufficient_capacity` if and only if `required_bits > capacity_bits`, with the reported minimum duration and provided duration consistent with those same numbers.

**Validates: Requirements 16.3, 16.4, 16.7**

### Property 23: Reference_Mode embeds only the Reference_ID and resolves back to the stored image

For any image submitted under Reference_Mode, the Watermark_Codec payload embedded in the audio SHALL decode to a Reference_ID (and not the image bytes), and looking up that Reference_ID in the Object_Store SHALL return exactly the image bytes that were submitted.

**Validates: Requirements 16.13**

### Property 24: Reference download is gated on verified status

For any extract result carrying a Reference_ID, the API SHALL return a download URL for the stored image if and only if the extraction status is `verified`.

**Validates: Requirements 16.15, 16.16**

### Property 25: Pre-signed URL expiry matches configuration

For any configured presign TTL and any request time, a generated pre-signed upload or download URL SHALL expire at request time plus the configured TTL.

**Validates: Requirements 4.2**

### Property 26: Storage key ownership is enforced

For any user and any storage key referenced by a Job, the API SHALL accept the Job only if the key lies under that user's prefix and the object exists, and SHALL return HTTP 403 otherwise.

**Validates: Requirements 4.3, 4.4**

### Property 27: Job ownership filtering

For any set of Jobs with varying owners and any authenticated user, listing Jobs SHALL return exactly the subset owned by that user, and retrieving a Job owned by a different user SHALL return HTTP 404.

**Validates: Requirements 3.5**

### Property 28: Token verification matches all four checks

For any JSON Web Token and any Identity_Provider signing-key set, the API SHALL accept the token if and only if its signature, issuer, audience, and expiry all pass verification against that key set, and SHALL otherwise return HTTP 401 with a machine-readable error code.

**Validates: Requirements 3.2, 3.3**

### Property 29: JWKS cache refetches only on an unknown key id

For any sequence of tokens referencing key identifiers, the API SHALL fetch the JWKS endpoint again if and only if a token references a key identifier not already in the cache.

**Validates: Requirements 3.8**

### Property 30: Idempotent Job creation returns the first Job

For any sequence of two or more Job-creation requests sharing the same client-supplied idempotency key, exactly one Job row SHALL exist afterward, and every request in the sequence SHALL receive that same Job identifier.

**Validates: Requirements 5.10**

### Property 31: Repeated task execution yields exactly one result and one final status

For any Job and any number of duplicate executions of its Celery task (simulating at-least-once redelivery), the system SHALL end with exactly one result object in the Object_Store and exactly one final status recorded in PostgreSQL.

**Validates: Requirements 5.13, 5.15**

### Property 32: Transient failures retry up to the configured limit

For any sequence of consecutive transient failures of length N raised while running a Job's task, the Worker SHALL retry up to 3 times with exponential backoff; the task SHALL succeed if N is at most 3 (and the (N+1)-th attempt would succeed) and SHALL be marked `failed` after exactly 3 retries if N exceeds 3.

**Validates: Requirements 5.6**

### Property 33: Stuck Jobs time out

For any Job whose `started_at` is older than the configured `JOB_TIMEOUT_SECONDS`, the reaper SHALL mark it `failed` with error code `timeout`; for any Job within the timeout window, the reaper SHALL leave its status unchanged.

**Validates: Requirements 5.7, 5.11**

### Property 34: Domain failures are typed, not returned as strings

For any failure condition the Core_Library raises (insufficient capacity, unsupported format, invalid payload, invalid strength, decode failure), the Worker SHALL catch a typed exception, SHALL record its stable error code and user-safe message on the Job, and SHALL NOT store the exception's message or any string in the field that normally holds a successful result key.

**Validates: Requirements 5.3, 5.4**

### Property 35: Rate limiting counts requests per window and per scope

For any identity (authenticated user or anonymous client) issuing N requests to a non-exempt endpoint within one rate-limit window, the API SHALL return HTTP 429 for requests beyond the configured per-minute limit and SHALL allow requests at or under the limit; for any request to a path listed in `RATE_LIMIT_EXEMPT_PATHS`, the API SHALL never return 429 regardless of N.

**Validates: Requirements 15.5, 15.6, 15.7**

> This property encodes the recommended, unconfirmed behaviour that liveness and readiness are exempt (see "Items for user confirmation" in the Overview). If the user declines the exemption, the exempt-path clause and the default value of `RATE_LIMIT_EXEMPT_PATHS` are removed and Property 35 is restated as a single two-case threshold property without an exemption clause.

### Property 36: Request ID is consistent between response and logs

For any request, whether or not it carries an incoming request id, the `X-Request-ID` value on the response SHALL equal the request id recorded in every log line emitted while handling that request.

**Validates: Requirements 15.4**

### Property 37: Startup fails on missing or malformed configuration, naming the variable

For any environment-variable mapping with one or more required variables missing or malformed, the Settings_Loader SHALL fail to start and its error message SHALL name at least one of the affected variables; for any complete, well-formed mapping, it SHALL start successfully.

**Validates: Requirements 1.2**

### Property 38: Unsupported Payload type is rejected (pending confirmation)

For any embed request naming a `payload_type` value other than `image`, `text`, or `reference`, the API SHALL reject the request with HTTP 422.

**Validates: Requirements 7.0**

> Requirement 7.0 does not exist yet in `requirements.md`. It is a placeholder number for the recommended new criterion described under "Items for user confirmation" in the Overview. This property is held out of the CI-blocking suite until the user confirms the criterion and it is added to Requirement 7 with a real number.

### Property 39: Pre-signed URLs use the public endpoint and internal calls use the internal endpoint

For any pair of distinct configured endpoints `S3_INTERNAL_ENDPOINT` and `S3_PUBLIC_ENDPOINT`, any bucket, and any storage key, every URL returned by `presign_put` and `presign_get` SHALL have the scheme, host, and port of `S3_PUBLIC_ENDPOINT` and SHALL NOT contain the host of `S3_INTERNAL_ENDPOINT`, and every request that `storage.py` sends for `head`, `delete`, and Worker transfers SHALL target `S3_INTERNAL_ENDPOINT`. When `S3_PUBLIC_ENDPOINT` is unset, pre-signed URLs SHALL use the internal endpoint.

**Validates: Requirements 18.13, 18.14**

### Property 40: Init_Service is idempotent

For any number N of consecutive Init_Service runs (N at least 1) against the same Local_Emulator, with any combination of the bucket already existing or not and any previous lifecycle configuration, the final state SHALL be one bucket and exactly one lifecycle Expiration rule with the configured Days value and Prefix filter, no objects left by the probe, and every run SHALL exit with status 0.

**Validates: Requirements 18.11, 18.25**

> Properties 39 and 40 cover the testable parts of Requirement 18. The other criteria are smoke, configuration, or documentation checks (compose contents, loopback binding, telemetry off, ordering, `.gitignore`, README text, same image and setup in CI). They are covered by the example tests listed in the Testing Strategy, not by properties. Criterion 18.8 (read-only mount and `AWS_CA_BUNDLE`) and 18.12 (no start after a failed Init_Service) are verified by a compose config test and a failure-injection example test.

## Error Handling

### Error taxonomy

| Layer | Mechanism | Example |
|---|---|---|
| `watermark_core` | Typed exceptions (`WatermarkError` subclasses) carrying `code` and `user_message`; never a string return value | `InsufficientCapacity(code="insufficient_capacity", capacity_bits=.., min_duration_s=..)` |
| API request validation | Pydantic `ValidationError` to HTTP 422 with field-level details | Bad `payload_type`, text too long, key too short |
| API authorization | `AuthError` to HTTP 401 (token) or 403 (ownership) | Expired token, wrong storage prefix |
| API not found | Explicit lookup miss to HTTP 404 | Unknown Job id, another owner's Job |
| API rate limiting | `RateLimitExceeded` to HTTP 429 with `Retry-After` | Burst beyond per-minute limit |
| Worker domain failure | Catch `WatermarkError`, write `error_code` + `user_message` to the Job, do not retry | `decode_failed`, `unsupported_format` |
| Worker transient failure | Catch `TransientError` (Redis, S3, network), Celery `autoretry_for` with backoff, cap 3 | S3 timeout, connection reset |
| Worker crash or redelivery | `acks_late` plus compare-and-set status transitions absorb duplicate delivery; reaper absorbs a lost Worker | Task killed mid-run |
| Infra | Terraform `validation` blocks fail `plan`/`apply` with a message naming the offending variable | Non-Multi-AZ Redis in `prod` |

### Principles

- Every error surfaced to a client carries a stable machine-readable code, never a raw stack trace or file path (Req 5.3).
- The full exception and stack trace go to the structured log, keyed by Job id or request id, for operators (Req 5.5).
- Logs and responses pass through the redaction filter before being written or returned, so Watermark_Keys, Access_Tokens, and passwords never appear (Req 2.5, 8.12; Property 15).
- Domain errors are not retried; transient errors are retried a bounded number of times, then become domain failures (`failed`, code naming the exhausted retry).
- A Job never ends in an ambiguous state: every code path reaches exactly one of `finished` or `failed` (Property 31, Property 34).

## Testing Strategy

### Unit and integration tests

- `watermark_core`: unit tests for the header parser, CRC, HKDF derivation against fixed test vectors (to catch any future platform-dependent drift), and each `AudioFormatHandler`. One regression test registers a dummy handler and asserts the Embedder and Extractor modules are byte-for-byte unchanged (Req 9.9).
- API: integration tests against FastAPI's test client with a real PostgreSQL, Redis, and the Local_Emulator (AWS Emulator), covering the endpoint table in Components and Interfaces, the `/health/ready` dependency checks, and the OpenAPI schema drift check. The tests and the CI_Pipeline use the same emulator image build, Init_Service, bucket, and lifecycle rule setup as the Local_Stack (Req 14.4, 18.19). A shared `make` target and the compose files (`docker-compose.yml`, plus `docker-compose.ci.yml` for port and cache settings only) start the services, so no test-only emulator setup exists. Tests read the CA and credentials from the Emulator_State_Folder like any other container.
- Local_Stack example tests (smoke or integration, not PBT): the Init_Service creates the bucket and lifecycle rule and verifies the stored rule and the `x-amz-expiration` stamp on a probe object (Req 18.11, 18.25); a second Init_Service run against the same emulator exits 0 with no change (idempotence); the compose file publishes the emulator port on `127.0.0.1` only and sets `EMULATOR_TELEMETRY=off` (Req 18.6, 18.10); the API and the Worker do not start when the Init_Service exits non-zero (Req 18.12); a config-lint test asserts that API and Worker images are identical between local and CI (Req 18.20).
- Worker: integration tests with a real Redis broker exercising retry, reaper, and the compare-and-set idempotency path using forced duplicate delivery.
- IaC: `terraform validate`, `tflint`, a static security scan, and `terraform plan` snapshots per module; the `prod` Redis validation rule gets one unit test with a non-Multi-AZ input and one with a compliant input.
- Mobile: widget tests for sign-in, upload, capacity, and result screens; unit tests for state management and API error mapping; `flutter analyze` with zero issues.
- Static/structural checks: an import-lint test fails CI if `watermark_core` imports FastAPI, Pydantic, SQLAlchemy, Celery, or boto3 (Req 17.2); a single test asserts the Celery task signature and call site pass only `job_id` and `owner_id`, never a token (Req 3.6).

### Property-based tests

PBT applies to `watermark_core` (pure signal-processing and codec logic) and to the request-validation, capacity, rate-limiting, and job-lifecycle logic in the API and Worker, all of which are pure functions of their inputs once I/O is mocked. It does not apply to Terraform plans, the Flutter UI, or the fixed named-attack corpus in the Robustness_Suite (Req 8.5–8.7, 8.14), which remain benchmark/integration tests with example inputs and measured thresholds rather than "for all inputs" claims.

- Library: [Hypothesis](https://hypothesis.readthedocs.io/) for Python, used across `watermark_core`, the API, and the Worker test suites.
- Each property in the Correctness Properties section above maps to exactly one Hypothesis test, configured for a minimum of 100 examples (`@settings(max_examples=100)` or higher for cheap pure-function properties).
- Each test is tagged with a comment referencing its design property, for example:

```python
# Feature: watermark-platform-modernisation, Property 1: For any valid Payload and any
# Watermark_Key, decode(encode(payload, key), key) equals payload.
@settings(max_examples=100)
@given(payload=payloads(), key=watermark_keys())
def test_codec_round_trip(payload, key):
    ...
```

- Expensive properties that embed real audio (Properties 2, 3, 5, 6, 12, 13) use short synthetic audio buffers (fractions of a second, generated in-memory) rather than the full sample corpus, so 100+ iterations stay fast; the Robustness_Suite separately measures real-world attack recovery on the full corpus as an integration benchmark.
- Properties that touch S3 or Redis (8, 19, 22, 23, 25, 26, 30, 31, 32, 35, 39, 40) run against the Local_Emulator and Redis containers already used for integration tests (the same emulator setup as the Local_Stack and the CI_Pipeline), or against in-memory fakes behind the same interface when iteration count makes the container too slow; both paths assert the same property.
- Property 35's exempt-path clause is written so it can be deleted with a one-line diff if the user declines the recommended exemption (see Overview and the note under Property 35).
- Property 38 is written but held out of the default CI-blocking suite (marked informational) until Requirement 7 is amended to include the unsupported-payload-type criterion, consistent with it not yet being an approved requirement.
