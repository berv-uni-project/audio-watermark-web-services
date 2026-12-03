# Implementation Plan: Watermark Platform Modernisation

## Overview

The design is written in Python (backend), Terraform (infra), and Dart/Flutter (mobile), so no language question is needed. Work is ordered so each area can be built and tested on its own:

1. Monorepo skeleton and tooling.
2. `watermark_core` (framework-free): codec, compressor, capacity, formats, algorithms, Robustness_Suite.
3. Backend shared modules, then the API, then the Worker.
4. Local stack (Local_Emulator, Init_Service, compose, make targets).
5. Infrastructure (Terraform), CI (GitHub Actions), and the Flutter app. These three depend only on the API contract and can run in parallel after the backend checkpoint.
6. Documentation, pending-confirmation items, removal of legacy code, and the steering file update.

Property-based tests use Hypothesis, with at least 100 examples each, and each carries a comment `Feature: watermark-platform-modernisation, Property N: ...`. Properties 35 (exempt-path clause) and 38 are tied to the two unconfirmed items and live in task 15. Do not implement task 15 until the user confirms the items.

## Tasks

- [x] 1. Monorepo skeleton and tooling
  - [x] 1.1 Create the monorepo layout and root task runner
    - Create `backend/`, `infra/`, `mobile/`, `docs/`, `scripts/` and `backend/watermark_core/`, `backend/api/`, `backend/worker/`, `backend/alembic/`, `backend/tests/`
    - Move `sample/` under `backend/tests/data/` and add `.gitattributes` for Git LFS on large samples
    - Add `CODEOWNERS` mapping each top-level directory, a root `Makefile` with stub targets (`up`, `down`, `test`, `lint`, `schema`, `migrate`, `deploy`), and `.gitignore` entries for `.env`, credential files, `.aws/`, `emulator-state/`, `*.pem`
    - _Requirements: 1.7, 13.1, 13.2, 13.3, 13.4, 13.5, 13.6, 13.7, 13.9, 13.10, 18.9_

  - [x] 1.2 Create pinned requirements subsets and lint/test configuration
    - Create `backend/requirements-core.txt`, `-api.txt`, `-worker.txt`, `-lint.txt` with exact versions (numpy, scipy, Reed-Solomon library, FastAPI, Pydantic, SQLAlchemy 2, Alembic, Celery, boto3, PyJWT, Hypothesis, pytest, ruff, pylint, `pylint_pydantic`, `pylint_celery`)
    - Add `pyproject.toml` for ruff and pytest, and a pylint config
    - _Requirements: 2.11, 17.12, 17.13, 17.14, 17.15_

- [x] 2. watermark_core: types, key derivation, compressor, codec, capacity
  - [x] 2.1 Define core types, typed errors, and Robustness_Profiles
    - Implement `PayloadType`, `ImageMode`, `ExtractStatus`, `AudioBuffer`, `ExtractResult`, `WatermarkError` subclasses with `code` and `user_message`, and `RobustnessProfile` with at least three profiles loaded from configuration values
    - _Requirements: 5.4, 16.1, 17.1_

  - [x] 2.2 Implement KeyDerivation
    - HKDF-SHA256 deriving seed, MAC key, and sync key (at least 128 bits), and a deterministic PCG64 stream seeded from the output
    - _Requirements: 6.2, 6.3_

  - [x] 2.3 Write property test for key derivation
    - **Property 4: Key derivation is deterministic and not a character-code sum**
    - **Validates: Requirements 6.2, 6.3**

  - [x] 2.4 Implement PayloadCompressor
    - Lossless packing for 1-bit, palette (up to 256 colours), and 8-bit greyscale images
    - _Requirements: 16.9, 16.10_

  - [x] 2.5 Write property test for the compressor
    - **Property 21: Payload compressor round trip**
    - **Validates: Requirements 16.9, 16.10**

  - [x] 2.6 Implement WatermarkCodec
    - Header (magic, version, type, length, width, height, mode, CRC-16), body, truncated HMAC Integrity_Tag, Reed-Solomon ECC with a stronger header rate
    - Text payloads as UTF-8, reference payloads as 64-bit IDs
    - _Requirements: 6.1, 6.10, 6.14, 7.1, 7.6_

  - [x] 2.7 Write property test for the codec
    - **Property 1: Watermark codec round trip**
    - **Validates: Requirements 6.14**

  - [x] 2.8 Implement CapacityEstimator
    - `capacity_bits`, `required_bits`, `min_duration_s`, `check`, counting header, tag, and ECC overhead
    - _Requirements: 16.3, 16.4_

  - [x] 2.9 Write unit tests for core primitives
    - Fixed HKDF test vectors, header parser and CRC edge cases, capacity examples (for example 4,096 bits at 100 bps)
    - _Requirements: 6.3, 6.10, 16.3, 16.19_

- [x] 3. watermark_core: audio formats
  - [x] 3.1 Implement AudioFormatHandler, FormatRegistry, and the WAV handler
    - Content-based detection, decode to PCM, encode preserving sample rate, channels, and bit depth (8/16/24/32-bit PCM and 32-bit float), `lossy` flag, supported-format listing
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.8, 6.6_

  - [x] 3.2 Write property test for format detection
    - **Property 17: Format detection relies on content, not extension**
    - **Validates: Requirements 9.3**

- [ ] 4. watermark_core: algorithms and Robustness_Suite
  - [x] 4.1 Implement the `ss-v1` Embedder
    - Keyed spread-spectrum in the chosen transform band, sync preamble, repetition of copies along the timeline, same bits in every channel, SNR clamp of at least 30 dB in the default profile, strength range validation, `insufficient_capacity` with capacity and minimum duration
    - _Requirements: 6.1, 6.4, 6.5, 6.7, 6.8, 6.9, 6.15, 6.18, 8.9_

  - [x] 4.2 Implement the `ss-v1` Extractor
    - Blind extraction, sync search across offsets, soft-decision combination of copies, ECC decode, header parse, tag check, status `verified`/`unverified`/`not_found`, BER estimate, corrected-symbol count
    - _Requirements: 6.11, 6.12, 8.1, 8.2, 8.3, 8.4, 8.8, 8.9_

  - [x] 4.3 Port the legacy DWT algorithm and implement AlgorithmRegistry
    - Port `web_services/embedder.py` and `embedder_fix.py` logic to `dwt-legacy-v1` (additive, non-blind, needs original audio and image size), default `ss-v1`, extractor chosen by header version
    - Register `qim-v1` only through the registry interface, without implementing it unless benchmarks justify it
    - _Requirements: 6.16, 6.17, 6.18, 6.19, 6.20_

  - [ ] 4.4 Write property test for embed-extract round trip
    - **Property 2: Embed-extract round trip across algorithms**
    - **Validates: Requirements 6.10, 6.11, 6.13, 6.16, 6.17, 6.19**

  - [ ] 4.5 Write property test for determinism
    - **Property 3: Embedding is deterministic**
    - **Validates: Requirements 6.15**

  - [ ] 4.6 Write property test for audio metadata preservation
    - **Property 5: Audio metadata is preserved**
    - **Validates: Requirements 6.6, 9.4**

  - [ ] 4.7 Write property test for the SNR floor
    - **Property 6: Default profile meets the SNR floor**
    - **Validates: Requirements 6.7**

  - [ ] 4.8 Write property test for strength validation
    - **Property 7: Strength validation matches the documented range**
    - **Validates: Requirements 6.8**

  - [ ] 4.9 Write property test for insufficient capacity
    - **Property 8: Insufficient capacity is reported consistently**
    - **Validates: Requirements 6.9**

  - [ ] 4.10 Write property test for text round trip
    - **Property 10: Text round trip preserves non-ASCII content**
    - **Validates: Requirements 7.4**

  - [ ] 4.11 Write property test for verification status
    - **Property 11: Verification status reflects key correctness and tampering**
    - **Validates: Requirements 8.1, 8.2, 8.3, 8.4**

  - [ ] 4.12 Write property test for synchronisation search
    - **Property 12: Synchronisation search survives cropping and shifting**
    - **Validates: Requirements 8.8**

  - [ ] 4.13 Write property test for repeated copies
    - **Property 13: Repeated copies improve or preserve recovery**
    - **Validates: Requirements 8.9**

  - [ ] 4.14 Implement the Robustness_Suite and benchmark
    - Attack set (MP3/AAC 128 kbps, resample, scale 0.5/2.0, AWGN 30 dB, 10 percent truncation, 1 s deletion, low-pass 8 kHz, 8-bit requantisation), default Attack_Profile, reference corpus, smoke subset, 95 percent recovery gate, report of measured Net_Bit_Rate and recovery per profile
    - _Requirements: 8.5, 8.6, 8.7, 8.14, 16.2, 16.20_

  - [ ] 4.15 Write unit and structural tests for the core
    - Port existing `test_embedder.py` cases to pytest, import-lint test that fails on FastAPI/Pydantic/SQLAlchemy/Celery/boto3 imports in `watermark_core`, dummy-handler test proving Embedder and Extractor are unchanged
    - _Requirements: 9.7, 9.9, 17.2, 17.15_

- [ ] 5. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 6. Backend shared modules
  - [ ] 6.1 Implement the Settings_Loader
    - Pydantic settings for every variable in the design (database, Redis, token settings, S3 internal/public endpoints, bucket, caps, profile table, rate limits, lifecycle), failing with the variable name, refusing the development secret when debug is false, validating HTTPS endpoints and `AWS_CA_BUNDLE`, refusing emulator hosts when debug is false
    - _Requirements: 1.1, 1.2, 1.5, 1.6, 1.8, 18.13_

  - [ ] 6.2 Implement redacting JSON logging
    - JSON-per-line logger with timestamp, level, service, request or Job id, and a filter that removes tokens, Watermark_Keys, and passwords
    - _Requirements: 2.4, 2.5_

  - [ ] 6.3 Implement SQLAlchemy models and the initial Alembic migration
    - `jobs` (unique `(owner_id, idempotency_key)`, indexes) and `references` tables, fresh migration history
    - _Requirements: 5.1, 5.2, 13.8, 17.6_

  - [ ] 6.4 Implement `storage.py`
    - Only module importing boto3, internal client and public signing client, `presign_put`, `presign_get`, `head`, `delete`, path-style addressing locally
    - _Requirements: 4.1, 4.2, 4.6, 4.8, 18.13, 18.14_

  - [ ] 6.5 Write property test for Settings_Loader
    - **Property 37: Startup fails on missing or malformed configuration, naming the variable**
    - **Validates: Requirements 1.2**

  - [ ] 6.6 Write property test for pre-signed URL expiry
    - **Property 25: Pre-signed URL expiry matches configuration**
    - **Validates: Requirements 4.2**

  - [ ] 6.7 Write property test for endpoint separation
    - **Property 39: Pre-signed URLs use the public endpoint and internal calls use the internal endpoint**
    - **Validates: Requirements 18.13, 18.14**

- [ ] 7. API (FastAPI)
  - [ ] 7.1 Implement the configuration-driven TokenVerifier
    - Signature, issuer, audience, expiry checks, JWKS cache with refetch on unknown `kid`, 401 with machine-readable codes, no provider constants
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.7, 3.8_

  - [ ] 7.2 Write property test for token verification
    - **Property 28: Token verification matches all four checks**
    - **Validates: Requirements 3.2, 3.3**

  - [ ] 7.3 Write property test for the JWKS cache
    - **Property 29: JWKS cache refetches only on an unknown key id**
    - **Validates: Requirements 3.8**

  - [ ] 7.4 Implement the Redis rate limiter
    - Fixed-window counter keyed by user or anonymous client IP, configurable limits (default 60 per minute), 429 with `Retry-After`. No exemption list yet (see task 15)
    - _Requirements: 15.5, 15.6, 15.7_

  - [ ] 7.5 Write property test for rate limiting
    - **Property 35: Rate limiting counts requests per window and per scope**
    - Cover the threshold clause only. The exempt-path clause is tested in task 15.4
    - **Validates: Requirements 15.5, 15.6, 15.7**

  - [ ] 7.6 Build the app factory, middleware, health, formats, metrics, and OpenAPI export
    - Request-ID middleware, logging, rate limit and auth wiring, `/health/live`, `/health/ready`, `/formats`, metrics, schema export script that writes `docs/openapi.yaml`
    - _Requirements: 2.1, 2.2, 3.1, 9.6, 12.3, 15.1, 15.4, 17.4, 17.5_

  - [ ] 7.7 Write property test for request ID consistency
    - **Property 36: Request ID is consistent between response and logs**
    - **Validates: Requirements 15.4**

  - [ ] 7.8 Implement upload and capacity endpoints and request validation
    - `/uploads`, `/capacity`, text length and UTF-8 checks, key length, image dimension and size caps, audio size cap, unsupported format (415 with list)
    - _Requirements: 4.1, 4.5, 7.2, 7.5, 7.7, 8.13, 9.5, 16.5, 16.11, 16.12_

  - [ ] 7.9 Write property test for text validation
    - **Property 9: Text payload length and encoding validation**
    - **Validates: Requirements 7.2, 7.7**

  - [ ] 7.10 Write property test for key length
    - **Property 16: Watermark_Key minimum length is enforced**
    - **Validates: Requirements 8.13**

  - [ ]* 7.11 Write property test for size caps
    - **Property 19: Upload size caps are enforced per asset type**
    - **Validates: Requirements 4.5, 16.12**

  - [ ] 7.12 Write property test for image dimension cap
    - **Property 20: Image dimension cap is enforced**
    - **Validates: Requirements 16.11**

  - [ ] 7.13 Write property test for capacity arithmetic
    - **Property 22: Capacity arithmetic is consistent end to end**
    - **Validates: Requirements 16.3, 16.4, 16.7**

  - [ ] 7.14 Implement Job create, list, and get
    - `Idempotency-Key`, ownership prefix check (403), object existence check, capacity check (422 `insufficient_capacity`), owner filtering (404), 201 with status URL, enqueue only `job_id` and `owner_id`, short-lived Watermark_Key entry in Redis, download URL on finish, SHA-256 hashes on completion fields
    - _Requirements: 3.4, 3.5, 3.6, 4.3, 4.4, 4.8, 5.1, 5.8, 5.9, 5.10, 8.11, 8.12, 16.6, 16.7, 17.8, 17.9_

  - [ ] 7.15 Write property test for storage key ownership
    - **Property 26: Storage key ownership is enforced**
    - **Validates: Requirements 4.3, 4.4**

  - [ ] 7.16 Write property test for Job ownership filtering
    - **Property 27: Job ownership filtering**
    - **Validates: Requirements 3.5**

  - [ ] 7.17 Write property test for idempotent Job creation
    - **Property 30: Idempotent Job creation returns the first Job**
    - **Validates: Requirements 5.10**

  - [ ] 7.18 Implement Reference_Mode and reference deletion
    - Store full-resolution image under the owner prefix, generate Reference_ID, embed only the ID, gate the stored-image URL on `verified`, `DELETE /references/{id}`, configurable retention
    - _Requirements: 16.13, 16.14, 16.15, 16.16, 16.17, 16.18_

  - [ ] 7.19 Write property test for Reference_Mode payload
    - **Property 23: Reference_Mode embeds only the Reference_ID and resolves back to the stored image**
    - **Validates: Requirements 16.13**

  - [ ] 7.20 Write property test for reference download gating
    - **Property 24: Reference download is gated on verified status**
    - **Validates: Requirements 16.15, 16.16**

  - [ ] 7.21 Write property test for unsupported format rejection
    - **Property 18: Unknown formats are rejected with the supported list**
    - **Validates: Requirements 9.5**

  - [ ] 7.22 Write property test for key secrecy in output
    - **Property 15: Watermark_Key never appears in observable output**
    - **Validates: Requirements 8.12**

- [ ] 8. Worker (Celery)
  - [ ] 8.1 Configure the Celery app
    - Redis broker and result backend, `task_acks_late`, `task_reject_on_worker_lost`, visibility timeout above max Job duration, queue `default`, Watermark_Key read-and-delete from the short-lived Redis entry
    - _Requirements: 5.12, 5.14, 17.8_

  - [ ] 8.2 Implement `run_embed` and `run_extract`
    - Compare-and-set `queued` to `started` and `started` to `finished`, deterministic result key, decoded-audio capacity re-check, typed-error mapping to `failed` with code and safe message, full trace to log, transient retry up to 3 times with backoff, hashes and extract metadata on the Job
    - _Requirements: 5.3, 5.4, 5.5, 5.6, 5.13, 5.15, 8.4, 8.11, 16.8_

  - [ ] 8.3 Implement the reaper, health check, and graceful shutdown
    - Periodic task failing stuck Jobs with `timeout`, broker ping script, SIGTERM warm shutdown with configurable grace period
    - _Requirements: 2.3, 2.9, 5.7, 5.11_

  - [ ] 8.4 Write property test for duplicate task execution
    - **Property 31: Repeated task execution yields exactly one result and one final status**
    - **Validates: Requirements 5.13, 5.15**

  - [ ] 8.5 Write property test for transient retries
    - **Property 32: Transient failures retry up to the configured limit**
    - **Validates: Requirements 5.6**

  - [ ]* 8.6 Write property test for the reaper
    - **Property 33: Stuck Jobs time out**
    - **Validates: Requirements 5.7, 5.11**

  - [ ]* 8.7 Write property test for typed failures
    - **Property 34: Domain failures are typed, not returned as strings**
    - **Validates: Requirements 5.3, 5.4**

  - [ ] 8.8 Write property test for output hashes
    - **Property 14: Output hash matches the stored audio bytes**
    - **Validates: Requirements 8.11**

  - [ ] 8.9 Write static test for task arguments
    - Assert Celery task signatures and call sites carry only `job_id` and `owner_id`
    - _Requirements: 3.6, 17.9_

- [ ] 9. Local stack
  - [ ] 9.1 Create the Local_Emulator Dockerfile and the Init_Service
    - `backend/emulator/Dockerfile` installing the latest vendor Linux package (no version pin), Init_Service script (wait, create bucket, one lifecycle rule with Days and Prefix, read back, probe object with `x-amz-expiration` check, delete probe), idempotent, non-zero exit naming the failed step
    - _Requirements: 4.9, 18.4, 18.5, 18.11, 18.25_

  - [ ] 9.2 Create the API and Worker Dockerfiles
    - Pinned base tags, non-root user, entry script that exports emulator credentials from the mounted state folder only when `S3_INTERNAL_ENDPOINT` is set, one-off `alembic upgrade head` command
    - _Requirements: 2.7, 2.8, 2.11, 18.8, 18.20_

  - [ ] 9.3 Create compose files and `.env.example`
    - `docker-compose.yml` (postgres, redis, emulator, init, migrate, api, worker) with health checks and `depends_on` conditions, no `version` or `links`, emulator published on `127.0.0.1` only, `EMULATOR_TELEMETRY=off`, read-only state mount and `AWS_CA_BUNDLE`, `docker-compose.override.yml` (bind mounts, reload), `docker-compose.ci.yml`, `.env.example` with every variable and placeholders
    - _Requirements: 1.3, 1.4, 2.6, 2.10, 2.12, 4.7, 10.20, 18.1, 18.2, 18.3, 18.6, 18.7, 18.8, 18.10, 18.12, 18.15, 18.16_

  - [ ] 9.4 Implement the make targets
    - `up`, `down`, `emulator-restart`, `test`, `lint`, `schema`, `migrate`, `deploy`, with a `COMPOSE` variable for Podman or Docker
    - _Requirements: 10.14, 13.9, 14.4, 18.1, 18.19_

  - [ ]* 9.5 Write property test for Init_Service idempotence
    - **Property 40: Init_Service is idempotent**
    - **Validates: Requirements 18.11, 18.25**

  - [ ] 9.6 Write compose and local stack example tests
    - Resolved config has loopback-only emulator port, telemetry off, no `version`/`links`, API and Worker blocked when Init_Service fails, identical API and Worker images locally and in CI
    - _Requirements: 2.10, 18.6, 18.10, 18.12, 18.20_

- [ ] 10. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 11. Infrastructure (Terraform, OpenTofu compatible)
  - [ ] 11.1 Create the network, ecr, s3, rds, and elasticache modules
    - VPC and security groups, ECR repositories, S3 bucket with lifecycle rules, RDS (prod backups of at least 7 days, deletion protection, encryption), ElastiCache with a `validation` block rejecting non-Multi-AZ or non-failover prod, persistence in prod, single node allowed in dev and staging
    - _Requirements: 4.9, 10.1, 10.11, 10.12, 10.17, 10.18, 10.19, 10.21, 10.22_

  - [ ] 11.4 Create the auth0 module
    - Tenant API and Mobile_App application settings through the Auth0 Terraform provider
    - _Requirements: 3.9_

  - [ ] 11.2 Create the ecs_service, alb, iam, and secrets modules
    - Fargate services for API and Worker, ALB, least-privilege task roles scoped to own database, Redis, and bucket prefix, Secrets Manager entries injected as environment variables, no secrets in outputs
    - _Requirements: 1.6, 10.1, 10.6, 10.7_

  - [ ] 11.3 Create the monitoring and autoscaling modules
    - CloudWatch log groups and alarms (API 5xx, Job failure rate, queue depth, DB CPU and storage, Redis memory, restart loops), SNS notification, queue-length metric publisher, Application Auto Scaling target tracking with configurable min and max
    - _Requirements: 10.13, 15.2, 15.3_

  - [ ] 11.5 Create per-environment configuration and the deploy command
    - `infra/envs/dev|staging|prod/` with variable files, encrypted S3 backend with locking, `make deploy ENV=` and destroy command, prod protected resources
    - _Requirements: 10.2, 10.3, 10.4, 10.5, 10.16, 10.22_

  - [ ] 11.6 Write infrastructure tests
    - `terraform validate`, plan-assertion tests for the prod Redis validation rule (failing and compliant inputs), lifecycle rule and IAM policy checks that replace local tests
    - _Requirements: 4.9, 10.7, 10.21, 18.24_

- [ ] 12. CI (GitHub Actions)
  - [ ] 12.1 Create the backend workflow
    - Unit tests, Robustness_Suite smoke, ruff and pylint, OpenAPI drift check, `alembic check` and migration apply on empty PostgreSQL, image build, PostgreSQL and Redis service containers plus the Local_Emulator built and initialised as locally, `EMULATOR_TELEMETRY=off`
    - _Requirements: 8.14, 12.3, 14.3, 14.4, 17.7, 17.13, 17.14, 17.15, 18.10, 18.19_

  - [ ] 12.2 Create the infra workflow
    - Format check, validate, static security scan, plan with summary posted on the pull request, auto deploy to `dev` on merge, manual approval for `staging` and `prod`, OIDC authentication
    - _Requirements: 10.8, 10.9, 10.10_

  - [ ] 12.3 Create the mobile and docs workflows
    - Mobile: format, analyze, tests, Android debug build, generated-client drift check. Docs: link check
    - _Requirements: 11.2, 11.13, 12.8_

  - [ ] 12.4 Create the security workflow and Dependabot configuration
    - Dependency scan, secret scan, container image scan, CodeQL with a documented severity threshold, Dependabot for Actions, pip, Docker, pub, and Terraform
    - _Requirements: 14.6, 14.10_

  - [ ] 12.5 Create the image publish and release workflows
    - Push SHA-tagged images to ECR on merge to main, GitHub release with notes and mobile release artifacts on version tags
    - _Requirements: 14.7, 14.8_

  - [ ] 12.6 Add path filtering, caching, permissions, and the summary check
    - Run only the workflow for the changed top-level directory, always-reporting `summary` job, dependency caches for Python, Flutter, and Terraform providers, minimal `permissions`, actions pinned to full SHAs
    - _Requirements: 14.1, 14.2, 14.5, 14.10, 14.11, 14.12_

- [ ] 13. Flutter mobile app
  - [ ] 13.1 Scaffold the Flutter project with flavours
    - `mobile/` for Android and iOS, `dev`, `staging`, `prod` flavours reading API base URL and Auth0 settings at build time, no secrets in the bundle
    - _Requirements: 11.1, 11.11_

  - [ ] 13.2 Generate the API client from `docs/openapi.yaml`
    - Generation script wired to `make schema`, committed generated client
    - _Requirements: 11.2_

  - [ ] 13.3 Implement Auth0 sign-in
    - Authorization Code with PKCE through `flutter_appauth`, tokens in secure storage, silent refresh, sign-in prompt on refresh failure
    - _Requirements: 3.10, 3.11, 3.12_

  - [ ] 13.4 Implement the repository layer, error mapping, and state management
    - Upload to pre-signed URLs, capacity query, Job create and polling, error-message mapping with retry, offline detection that keeps user inputs
    - _Requirements: 11.4, 11.9, 11.10_

  - [ ] 13.5 Implement the screens
    - Pick audio and payload, capacity result with fits flag and minimum duration, the four alternatives when it does not fit, progress, result (download or share, text or image or Reference_Mode image, status, BER), Job history
    - _Requirements: 11.3, 11.4, 11.5, 11.6, 11.7, 11.8_

  - [ ] 13.6 Add theming and accessibility
    - Light and dark themes, screen-reader labels on interactive elements
    - _Requirements: 11.14_

  - [ ] 13.7 Write mobile tests
    - Unit tests for state management and API error mapping, widget tests for sign-in, upload, capacity, and result screens, `flutter analyze` clean
    - _Requirements: 11.12_

- [ ] 14. Documentation
  - [ ] 14.1 Write the README, architecture document, and ADRs
    - README (purpose, architecture, prerequisites, local quick start in 5 steps or fewer, Podman on Windows notes, known local gaps, CA trust steps and risk, tests, links), architecture diagrams and data flows, one ADR per Decision A to J plus one for the monorepo layout, cost estimate per Environment, repository size and Git LFS limits, branch protection setting
    - _Requirements: 10.14, 10.15, 12.1, 12.2, 12.4, 13.11, 14.11, 18.21, 18.22, 18.23_

  - [ ] 14.2 Write runbooks, algorithm and threat-model docs, guides, and contribution files
    - Runbooks (deploy, rollback, rotate secrets, restore database, scale Worker, diagnose failed Job), algorithm and header format, ECC parameters, threat model, measured robustness and Net_Bit_Rate, capacity table and Reference_Mode trade-offs, per-format re-encoding notes, developer guide for adding a format and an algorithm version, `CONTRIBUTING.md`, pull request template with a docs question
    - _Requirements: 8.10, 9.9, 9.10, 12.5, 12.6, 12.7, 12.8, 12.9, 12.11, 16.18, 16.19_

- [ ] 15. Pending-confirmation items (optional, do not implement until the user confirms)
  - [ ] 15.1 PENDING CONFIRMATION: Add rejection of unsupported payload types
    - Reject any `payload_type` other than `image`, `text`, `reference` with HTTP 422 through the Pydantic enum. First add the new acceptance criterion to Requirement 7 once the user approves
    - _Requirements: 7.5, 7.7_

  - [ ] 15.2 PENDING CONFIRMATION: Write property test for unsupported payload types
    - **Property 38: Unsupported Payload type is rejected (pending confirmation)**
    - Replace the placeholder requirement number 7.0 with the real number after Requirement 7 is amended
    - **Validates: Requirements 7.0 (placeholder)**

  - [ ] 15.3 PENDING CONFIRMATION: Exempt health endpoints from rate limiting
    - Add `RATE_LIMIT_EXEMPT_PATHS` (default `/health/live,/health/ready`) to settings and the rate limiter, keep the OpenAPI endpoint limited. Amend Requirement 15.6 once the user approves
    - _Requirements: 3.1, 15.6_

  - [ ] 15.4 PENDING CONFIRMATION: Write the exempt-path property test
    - **Property 35: Rate limiting counts requests per window and per scope (exempt-path clause)**
    - Exempt paths never return 429 regardless of request count
    - **Validates: Requirements 15.5, 15.6, 15.7**

- [ ] 16. Remove legacy code and references
  - [ ] 16.1 Delete GitLab CI and legacy Django, Firebase, and RabbitMQ code
    - Remove `.gitlab-ci.yml`, `audio_watermark_web_services/`, `web_services/` (after confirming task 4.3 ported the logic), `manage.py`, `Dockerfile`, `Web.Dockerfile`, `Celery.Dockerfile`, root `requirements*.txt`, `run_web.sh`, `run_celery.sh`, `.github/workflows/python.yml` and `docker.yml` superseded by the new workflows, the old root `docker-compose.yml` content, and Firebase credential references and `.gitignore` entries
    - _Requirements: 14.9, 17.10, 17.11, 12.10_

  - [ ] 16.2 Add a repository check for removed technologies
    - Test or script that fails when Django, Django REST Framework, RabbitMQ, Firebase, MinIO, or `.gitlab-ci.yml` appear in code, dependencies, configuration, credentials, or docs, other than ADR removal notes
    - _Requirements: 12.10, 14.9, 17.11_

- [ ] 17. Update the workspace steering file
  - Rewrite `.kiro/steering/project.md` for the new stack: monorepo layout, run commands (`make up`, `make test`, `make lint`, `make deploy`), test and lint commands from the new CI, conventions (exact version pins, ruff and pylint, no credentials, Core_Library import rule), and remove Django, Firebase, RabbitMQ, and GitLab CI references
  - _Requirements: 12.1, 12.10, 17.11_

- [ ] 18. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP.
- Task 15 is entirely pending the user's confirmation of the two open items in the design Overview.
- Task 16.1 must run after task 4.3, because the legacy algorithm is ported from `web_services/embedder.py`.
- Infrastructure (11), CI (12), and mobile (13) depend only on the API contract and can proceed in parallel after checkpoint 10.
- Capacity figures are assumptions until task 4.14 measures them. Update profile defaults and documentation with the measured values.
- Each property test references its design property number and requirements clause.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["2.1"] },
    { "id": 3, "tasks": ["2.2", "2.4", "2.8", "3.1"] },
    { "id": 4, "tasks": ["2.3", "2.5", "2.6", "3.2"] },
    { "id": 5, "tasks": ["2.7", "2.9", "4.1"] },
    { "id": 6, "tasks": ["4.2"] },
    { "id": 7, "tasks": ["4.3"] },
    { "id": 8, "tasks": ["4.4", "4.5", "4.6", "4.7", "4.8", "4.9", "4.10", "4.11", "4.12", "4.13", "4.14", "4.15"] },
    { "id": 9, "tasks": ["5"] },
    { "id": 10, "tasks": ["6.1", "6.2", "6.3", "6.4"] },
    { "id": 11, "tasks": ["6.5", "6.6", "6.7", "7.1", "7.4"] },
    { "id": 12, "tasks": ["7.2", "7.3", "7.5", "7.6"] },
    { "id": 13, "tasks": ["7.7", "7.8"] },
    { "id": 14, "tasks": ["7.9", "7.10", "7.11", "7.12", "7.13", "7.14"] },
    { "id": 15, "tasks": ["7.15", "7.16", "7.17", "7.18", "8.1"] },
    { "id": 16, "tasks": ["7.19", "7.20", "7.21", "7.22", "8.2"] },
    { "id": 17, "tasks": ["8.3", "9.1", "9.2"] },
    { "id": 18, "tasks": ["8.4", "8.5", "8.6", "8.7", "8.8", "8.9", "9.3"] },
    { "id": 19, "tasks": ["9.4", "9.5", "9.6"] },
    { "id": 20, "tasks": ["10"] },
    { "id": 21, "tasks": ["11.1", "11.4", "13.1"] },
    { "id": 22, "tasks": ["11.2", "13.2"] },
    { "id": 23, "tasks": ["11.3", "13.3", "13.4"] },
    { "id": 24, "tasks": ["11.5", "13.5", "13.6"] },
    { "id": 25, "tasks": ["11.6", "12.1", "12.2", "12.3", "12.4", "12.5", "13.7"] },
    { "id": 26, "tasks": ["12.6", "14.1", "14.2"] },
    { "id": 27, "tasks": ["15.1", "15.3"] },
    { "id": 28, "tasks": ["15.2", "15.4"] },
    { "id": 29, "tasks": ["16.1"] },
    { "id": 30, "tasks": ["16.2"] },
    { "id": 31, "tasks": ["17"] },
    { "id": 32, "tasks": ["18"] }
  ]
}
```
