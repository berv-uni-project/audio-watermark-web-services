# Requirements Document

## Introduction

The Audio Watermark Web Services project embeds an image or text watermark into audio and extracts it again. The project restarts from scratch with no data migration. This feature rebuilds it on a new stack and improves it in these areas: production-ready configuration, Auth0 authentication, Infrastructure as Code (IaC) on AWS, a stronger watermark scheme, capacity-based image sizing, tamper resistance, multi-format audio, documentation, a new Flutter client, and a monorepo with GitHub Actions CI.

Confirmed technology decisions (see "Open Decisions and Options"):

- Cloud: AWS, with the API and the Worker on ECS Fargate.
- IaC: Terraform. OpenTofu is compatible with the same code and may be used instead without changes to the requirements.
- Identity: Auth0, with JSON Web Token (JWT) validation against the Auth0 JWKS endpoint, driven by configuration.
- Storage: Amazon S3.
- Queue and cache: Redis (Amazon ElastiCache) as Celery broker and result backend, and for rate limiting.
- API framework: FastAPI with Pydantic validation and generated OpenAPI. Database access uses SQLAlchemy 2 with Alembic migrations on PostgreSQL.
- Background work: Celery for CPU-bound signal processing.
- Watermark logic: a framework-free Python package shared by the API and the Worker.
- Local object store: AWS Emulator (latest release, not pinned) replaces MinIO as the default local S3. MinIO Community Edition is archived and publishes no images.
- Container runtime: Podman 6.x or Docker. Compose files must work under both. The emulator has no prebuilt image, so the compose file builds it from the vendor Linux package with a Dockerfile.
- Local authentication: a shared Auth0 dev tenant (a real tenant that needs internet access). There is no mock token issuer.

Findings from the current code that drive these requirements:

- `embedder.py` adds the image pixels (scaled 0 to 1) directly to level-2 Haar DWT detail coefficients of one channel. Extraction is non-blind: it needs the original audio and the image size.
- The key only selects the number of Arnold scrambling rounds (10 to 30), so it gives almost no secrecy. The scheme has no error correction and no integrity check.
- Failures are returned as strings. `embed()` can return an error message where a file path is expected, and the task then stores it as if it were a result.
- `tasks.py` passes the user's access token as a Celery task argument and hard-codes a credential path and a storage bucket name.
- `views.py` has no authentication or ownership filtering. `docker-compose.yml` uses fixed dev passwords and has no health checks.

Out of scope and removed: Django, Django REST Framework, the Django admin (it is not replaced), RabbitMQ, Firebase (Auth, Storage, and credentials), and GitLab CI. Requirement 17 requires their removal. MinIO and any mock token issuer are also out of scope and removed. A browser upload client against the Local_Emulator is out of scope, because the Local_Emulator does not support CORS on pre-signed URLs (Requirement 18). Local testing covers the Flutter native client only.

Image size is limited by the amount of data that the audio can carry robustly, not by a fixed pixel size. Requirement 16 defines capacity estimation, payload compression, safety caps, and a reference mode. Capacity figures in this document (roughly 50 to 200 bits per second for robust, error-corrected embedding) are assumptions that benchmarks must validate.

## Glossary

- **Platform**: The whole system: backend, infrastructure code, mobile app, documentation, and CI.
- **API**: The FastAPI HTTP service.
- **Worker**: The Celery process that runs embed and extract jobs.
- **Core_Library**: The framework-free Python package `watermark_core` that holds the watermark logic and is used by the API and the Worker.
- **Job**: A persisted record of one embed or extract request, with status and result.
- **Embedder**: The component that writes a payload into audio.
- **Extractor**: The component that recovers a payload from audio.
- **Payload**: The watermark content. One of: an image, a text string, or a Reference_ID.
- **Watermark_Codec**: The component that converts a Payload to and from an encoded bit sequence, including ECC and Integrity_Tag.
- **Payload_Compressor**: The component in the Core_Library that losslessly packs an image Payload into fewer bits before encoding and unpacks it after decoding.
- **ECC**: Error-correcting code added to the bit sequence so that it can be recovered after bit errors.
- **Integrity_Tag**: A keyed message authentication code (MAC) over the Payload, stored with the bit sequence.
- **Watermark_Key**: A secret supplied by the user that seeds all keyed steps (position selection, spreading, tag computation).
- **Robustness_Profile**: A named preset (for example `standard`, `robust`, `max_robust`) that sets embedding strength, spreading factor, ECC rate, and the resulting net bit rate.
- **Net_Bit_Rate**: The number of Payload bits per second of audio that a Robustness_Profile can carry after ECC, spreading, header, and Integrity_Tag overhead, for a single copy of the Payload.
- **Capacity_Estimator**: The Core_Library function that computes the capacity of an audio file for a Robustness_Profile and the bits that a Payload needs.
- **Reference_Mode**: An embed option in which only a short Reference_ID is embedded and the full-resolution image is stored in the Object_Store.
- **Reference_ID**: A random 64-bit identifier that links a watermarked audio file to a stored image in Reference_Mode.
- **Audio_Format_Handler**: A component that decodes one audio container format to PCM samples and encodes PCM samples back. WAV is the first handler.
- **Format_Registry**: The lookup that maps a file format identifier to its Audio_Format_Handler.
- **Algorithm_Registry**: The lookup that maps a watermark algorithm identifier and version to an Embedder/Extractor pair.
- **Identity_Provider**: Auth0, the external service that authenticates users and issues JSON Web Tokens (JWT).
- **Access_Token**: A JWT issued by the Identity_Provider.
- **Object_Store**: Amazon S3, which holds uploaded and generated files. Locally, the Local_Emulator takes its place.
- **Local_Emulator**: AWS Emulator (https://github.com/aws/aws-emulator), the default local S3-compatible service. The Platform always uses its latest release. It serves HTTPS with a CA and credentials regenerated on every start, and keeps state in memory only.
- **Local_Stack**: The set of containers that run the Platform on a developer machine: PostgreSQL, Redis_Service, Local_Emulator, Init_Service, migration step, API, and Worker.
- **Init_Service**: A one-shot Local_Stack container that creates the bucket and the lifecycle rule in the Local_Emulator on every start.
- **Container_Runtime**: Podman 6.x (with a Podman machine on Windows and the docker-compose provider) or Docker.
- **Emulator_State_Folder**: The per-run folder `~/.aws/emulator/<port>/` in which the Local_Emulator writes its CA certificate and credentials.
- **Internal_Storage_Endpoint**: The S3 endpoint that containers inside the compose network use to reach the Object_Store.
- **Public_Storage_Endpoint**: The S3 endpoint that the API uses when signing pre-signed URLs for clients outside the compose network (host, phone, simulator).
- **Dev_Tenant**: The shared Auth0 tenant used for local development and CI.
- **Redis_Service**: The Redis instance (Amazon ElastiCache in AWS) used as Celery broker and result backend, and for rate limiting.
- **Settings_Loader**: The part of the API and Worker that reads configuration from environment variables.
- **Mobile_App**: The Flutter application in the monorepo.
- **IaC_Stack**: The Terraform definitions that provision all AWS resources of the Platform.
- **Environment**: One deployment target of the Platform: `dev`, `staging`, or `prod`.
- **Monorepo**: The single Git repository that holds infrastructure, backend, and mobile code.
- **CI_Pipeline**: The GitHub Actions workflows under `.github/workflows/`.
- **Robustness_Suite**: The automated test set that applies attacks to watermarked audio and measures recovery.
- **BER**: Bit error rate, the fraction of recovered Payload bits that differ from the original bits.
- **Attack_Profile**: A named set of attack types and strengths used by the Robustness_Suite (see Requirement 8).

## Requirements

### Requirement 1: Environment-based configuration

**User Story:** As an operator, I want all deployment settings to come from environment variables, so that the same image runs in every Environment without code changes.

#### Acceptance Criteria

1. THE Settings_Loader SHALL read database URL, Redis_Service URL, allowed hosts, debug flag, Identity_Provider settings, Object_Store settings, and log level from environment variables.
2. WHEN a required environment variable is missing or malformed at startup, THE Settings_Loader SHALL stop the process with a message that names the variable.
3. THE Platform SHALL contain no credential, token, or storage bucket name in source files, Dockerfiles, or `docker-compose.yml`, except values marked as local development defaults in a `.env.example` file.
4. THE Platform SHALL provide a `.env.example` file that lists every environment variable with a description and a safe local value.
5. WHILE the debug flag is false, THE API SHALL refuse to start if the application secret equals the development default.
6. WHERE AWS Secrets Manager is configured for the Environment, THE Settings_Loader SHALL accept secret values injected by ECS as environment variables.
7. THE repository `.gitignore` SHALL exclude `.env` files and credential files.
8. THE Settings_Loader SHALL read the safety caps and defaults of Requirement 16 (maximum image dimensions, maximum upload sizes, Robustness_Profile bit rates) from configuration.

### Requirement 2: Production readiness of runtime services

**User Story:** As an operator, I want health checks, structured logs, and safe container defaults, so that I can run and monitor the Platform in production.

#### Acceptance Criteria

1. THE API SHALL expose a liveness endpoint that returns HTTP 200 while the process runs.
2. THE API SHALL expose a readiness endpoint that returns HTTP 200 only WHEN the database, Redis_Service, and Object_Store are reachable, and HTTP 503 otherwise.
3. THE Worker SHALL expose a health check that succeeds only WHILE the Worker is connected to the Redis_Service.
4. THE API and THE Worker SHALL write logs to standard output as one JSON object per line, with timestamp, level, service name, and request or Job identifier.
5. THE API and THE Worker SHALL exclude Access_Tokens, Watermark_Keys, and passwords from log output.
6. THE `docker-compose.yml` file SHALL define a health check for every long-running service and make the API and the Worker wait for healthy dependencies and for successful completion of the Init_Service and the migration step.
7. THE container images SHALL run the application as a non-root user.
8. WHEN a deployment starts in a non-development Environment, THE Platform SHALL run Alembic migrations in an explicit one-off migration step that is separate from the API process start.
9. WHEN the API or the Worker receives SIGTERM, THE process SHALL stop accepting new work and finish in-flight work within a configurable grace period that defaults to 30 seconds.
10. THE `docker-compose.yml` file SHALL use the current Compose specification without the obsolete `version` key and without the obsolete `links` key, and SHALL run under both Podman and Docker as Container_Runtime.
11. THE Platform SHALL pin base image tags and Python dependencies to exact versions.
12. THE `docker-compose.yml` file SHALL define these services: PostgreSQL, Redis, the Local_Emulator, the Init_Service, a migration step, the API, and the Worker.

### Requirement 3: Authentication with Auth0

**User Story:** As a user, I want to sign in through a standard hosted login, so that I do not need a separate account system and the Platform stays simple to secure.

#### Acceptance Criteria

1. THE API SHALL require a valid Access_Token on every endpoint except the liveness endpoint, the readiness endpoint, and the OpenAPI schema endpoint.
2. WHEN a request carries an Access_Token, THE API SHALL verify signature, issuer, audience, and expiry against the Identity_Provider's published JWKS signing keys.
3. IF the Access_Token is missing, malformed, expired, or fails verification, THEN THE API SHALL return HTTP 401 with a machine-readable error code.
4. THE API SHALL derive the user identity from the verified Access_Token subject claim and store that value on each Job.
5. WHEN a user lists or retrieves Jobs, THE API SHALL return only Jobs owned by that user and return HTTP 404 for Jobs owned by another user.
6. THE API SHALL NOT pass an Access_Token to the Worker. THE API SHALL pass only the Job identifier and the verified user identity.
7. THE API SHALL read issuer URL, audience, claim names, and JWKS location from configuration, so that the token validation code contains no Auth0-specific constants.
8. THE API SHALL cache the JWKS signing keys and refresh them when a token references an unknown key identifier.
9. THE Platform SHALL configure the Auth0 tenant, API, and Mobile_App application through documented settings, managed by the IaC_Stack through the Auth0 Terraform provider or by a documented script.
10. THE Mobile_App SHALL sign users in through Auth0 hosted login using Authorization Code flow with PKCE, and SHALL store tokens in platform secure storage.
11. WHEN the Access_Token expires, THE Mobile_App SHALL obtain a new Access_Token with the refresh token without prompting the user.
12. IF the refresh of an expired Access_Token fails, THEN THE Mobile_App SHALL prompt the user to sign in.

### Requirement 4: File upload and Object_Store access

**User Story:** As a user, I want to upload audio and images and download results securely, so that large files do not pass through the API process.

#### Acceptance Criteria

1. WHEN a user requests an upload, THE API SHALL return a time-limited pre-signed S3 upload URL for a storage key under that user's prefix.
2. THE API SHALL limit pre-signed URL validity to a configurable duration that defaults to 15 minutes.
3. WHEN a user creates a Job, THE API SHALL verify that every referenced storage key lies under that user's prefix and that the object exists.
4. IF a Job references a storage key outside the user's prefix, THEN THE API SHALL return HTTP 403.
5. IF an uploaded object exceeds the configured maximum size, THEN THE API SHALL reject the Job with HTTP 413. The default maximum is 100 MB for audio and the limits of Requirement 16 for images.
6. THE Platform SHALL access the Object_Store through the S3 API in one module, with a configurable endpoint so that the Local_Emulator or a different S3-compatible container works locally.
7. THE `docker-compose.yml` file SHALL include the Local_Emulator as the local storage container for local development.
8. WHEN a Job finishes, THE API SHALL expose a time-limited pre-signed download URL for the result file.
9. WHEN a configurable retention period elapses for a file, THE Platform SHALL delete that file from the Object_Store through an S3 lifecycle rule, with a default retention of 30 days. Reference_Mode images follow Requirement 16. The Local_Emulator does not demonstrably delete expired objects, so Requirement 18.24 covers this criterion through IaC checks.

### Requirement 5: Job lifecycle and error handling

**User Story:** As a user, I want clear job statuses and errors, so that I know whether my watermark operation succeeded.

#### Acceptance Criteria

1. THE API SHALL record each Job in PostgreSQL with an identifier, owner, type (embed or extract), Payload type, algorithm identifier and version, Robustness_Profile, mode (embedded or reference), audio format, status, error code, creation time, and completion time.
2. THE Job status SHALL be one of `queued`, `started`, `finished`, or `failed`, and PostgreSQL SHALL be the source of truth for the status.
3. IF the Embedder or Extractor cannot complete, THEN THE Worker SHALL set the Job status to `failed` and store a stable error code and a user-safe message, without stack traces or file paths.
4. THE Embedder and THE Extractor SHALL signal failure by raising a typed exception and SHALL NOT return an error message in place of a result.
5. WHEN a Job fails, THE Worker SHALL write the full exception and stack trace to the log together with the Job identifier.
6. WHEN the Worker raises a transient error (Redis_Service, Object_Store, or network), THE Worker SHALL retry the Job up to 3 times with exponential backoff before marking it `failed`.
7. IF a Job stays in `started` longer than a configurable timeout, THEN THE Platform SHALL mark the Job `failed` with the error code `timeout`.
8. WHEN a Job is created, THE API SHALL return HTTP 201 with the Job identifier and a status URL, before any audio processing starts.
9. WHEN a user requests a Job that does not exist, THE API SHALL return HTTP 404.
10. WHEN the same create request is sent twice with the same client-supplied idempotency key, THE API SHALL return the first Job and SHALL NOT create a second one.
11. WHEN the Worker loses its connection or stops during a Job, THE Platform SHALL return the Job to the queue or mark it `failed`, and SHALL NOT leave it in `started` indefinitely.
12. THE Worker SHALL acknowledge each Celery task only after the task finishes (late acknowledgement) in every Environment.
13. THE Worker SHALL execute each embed and extract task idempotently.
14. THE Platform SHALL set the Celery visibility timeout to a value longer than the configured maximum Job duration.
15. THE Platform SHALL store exactly one result and one final Job status for each Job, regardless of how many times the task for that Job runs.

### Requirement 6: Robust image watermark embedding

**User Story:** As a content owner, I want the image watermark to survive common audio processing, so that I can still prove ownership after distribution.

#### Acceptance Criteria

1. THE Embedder SHALL embed the image Payload through the Payload_Compressor and the Watermark_Codec, which adds ECC and an Integrity_Tag.
2. THE Embedder SHALL derive embedding positions and any spreading sequence from the Watermark_Key, using a keyed pseudo-random generator that gives the same sequence for the same key on every platform and Python version.
3. THE Embedder SHALL use a key-to-seed derivation based on a standard key derivation function with at least 128 bits of output, and SHALL NOT use a sum of character codes.
4. THE Embedder SHALL spread each encoded bit over multiple samples or transform coefficients, so that localised damage does not remove a bit.
5. THE Embedder SHALL support both mono and multi-channel audio and SHALL embed the same Payload in every channel, or in a documented channel subset.
6. THE Embedder SHALL support 8-bit, 16-bit, 24-bit, and 32-bit PCM and 32-bit float input, and SHALL preserve the sample rate, channel count, and bit depth of the input.
7. THE Embedder SHALL limit the embedding strength so that the signal-to-noise ratio (SNR) between original and watermarked audio is at least 30 dB in the default Robustness_Profile.
8. WHERE the user supplies a strength setting, THE Embedder SHALL accept values within a documented range and reject others with a validation error.
9. IF the encoded Payload needs more bits than the audio capacity, THEN THE Embedder SHALL fail with the error code `insufficient_capacity` and report the capacity in bits and the minimum audio duration in seconds that the Payload needs.
10. THE Embedder SHALL write a header with a magic value, algorithm version, Payload type, Payload length, image width, image height, image mode, and a header checksum, protected by the same ECC, so that the Extractor needs no separate size argument.
11. THE Extractor SHALL recover the image Payload from watermarked audio and the Watermark_Key without requiring the original audio (blind extraction).
12. WHERE the original audio is supplied, THE Extractor SHALL use the original audio to improve recovery.
13. FOR ALL valid image Payloads, Watermark_Keys, and supported audio with enough capacity, embedding then extracting without modification SHALL recover an image identical to the input after reduction to the selected image mode (round-trip property).
14. FOR ALL valid Payloads, THE Watermark_Codec SHALL satisfy decode(encode(payload, key), key) equals payload (round-trip property).
15. WHEN embedding is performed twice on the same audio, with the same Payload, Watermark_Key, and Robustness_Profile, THE Embedder SHALL produce byte-identical output (determinism).
16. THE Embedder SHALL be selected through the Algorithm_Registry, and THE Extractor SHALL select the algorithm from the version in the embedded header, so that newer algorithm versions remain extractable by the correct code path.
17. THE existing DWT-based algorithm SHALL remain available in the Algorithm_Registry as a legacy algorithm identifier, SHALL be ported into the Core_Library, SHALL be selectable by the user through the algorithm field of the embed request, and SHALL NOT be the default.
18. THE Algorithm_Registry SHALL use the keyed spread-spectrum algorithm with ECC, a synchronisation pattern, and a keyed Integrity_Tag as the default algorithm for every embed request that names no algorithm.
19. WHEN a user selects the legacy algorithm, THE Embedder SHALL apply the legacy additive, non-blind scheme, and THE Extractor SHALL require the original audio and the image size for that algorithm.
20. WHERE the Robustness_Suite benchmark shows that a quantisation index modulation (QIM) variant improves measured Net_Bit_Rate or recovery rate over the default algorithm, THE Algorithm_Registry SHALL provide that variant as an additional non-default algorithm identifier.

### Requirement 7: Text watermark

**User Story:** As a content owner, I want to embed a short text such as an owner name or licence ID, so that I can mark audio without preparing an image.

#### Acceptance Criteria

1. WHEN a user requests an embed Job with a text Payload, THE Embedder SHALL encode the text as UTF-8 through the Watermark_Codec.
2. THE API SHALL accept text Payloads of 1 to 256 bytes in valid UTF-8.
3. WHEN a user requests an extract Job, THE Extractor SHALL read the Payload type from the embedded header and return the text, the recovered image, or the Reference_ID.
4. FOR ALL valid text Payloads, including those with non-ASCII characters, embedding then extracting without modification SHALL return the same text (round-trip property).
5. THE Mobile_App and THE API SHALL expose Payload type as a field of the embed request.
6. THE Embedder SHALL use the same ECC, key-derived positions, and Integrity_Tag for text as for images.
7. IF a text Payload is empty, exceeds 256 bytes, or is not valid UTF-8, THEN THE API SHALL reject the request with HTTP 422 and a validation message.
8. IF an embed request names a Payload type other than `image`, `text`, or `reference`, THEN THE API SHALL reject it with HTTP 422.

### Requirement 8: Tamper resistance

**User Story:** As a content owner, I want the watermark to resist removal, forgery, and damage, so that an extracted result can be trusted.

#### Acceptance Criteria

1. WHEN the Extractor recovers a Payload, THE Extractor SHALL verify the Integrity_Tag using the Watermark_Key and report the Payload as `verified`, `unverified`, or `not_found`.
2. IF the Integrity_Tag does not match, THEN THE Extractor SHALL report `unverified` and SHALL NOT report the Payload as authentic.
3. IF extraction with a wrong Watermark_Key is attempted, THEN THE Extractor SHALL report `not_found` and SHALL NOT return image noise as a recovered Payload.
4. THE Extractor SHALL include in each result the estimated BER before ECC correction and the number of corrected symbols.
5. THE Robustness_Suite SHALL apply each of the following attacks to watermarked audio and then extract: MP3 and AAC re-encoding at 128 kbps, resampling to 22.05 kHz and back to the original rate, amplitude scaling by 0.5 and 2.0, additive white Gaussian noise at 30 dB SNR, truncation of 10 percent from the start, deletion of a 1 second segment, low-pass filtering at 8 kHz, and 8-bit requantisation.
6. WHEN the audio carries a Payload and has passed any single attack in the default Attack_Profile, THE Extractor SHALL set the status of that item to `verified` WHEN the Integrity_Tag matches, independent of the aggregate recovery rate. The default Attack_Profile contains MP3 128 kbps, resampling, amplitude scaling, and noise at 30 dB SNR.
7. THE Robustness_Suite SHALL record the recovery rate for the stronger attacks (truncation, segment deletion, low-pass, requantisation) and publish the numbers in the documentation, without a pass threshold until the first measurement sets one.
8. WHERE the audio is cropped or shifted, THE Extractor SHALL search for the watermark synchronisation pattern within the audio to find the start offset.
9. WHERE the audio length exceeds the length needed for one copy, THE Embedder SHALL repeat the encoded Payload along the audio timeline, and THE Extractor SHALL combine repeated copies by soft-decision voting.
10. THE Platform SHALL document the threat model: attacker capabilities, attacks that the scheme resists, and attacks that it does not resist.
11. WHEN a Job completes, THE API SHALL record a SHA-256 hash of the input audio and the output audio on the Job record.
12. THE API SHALL NOT return the Watermark_Key in any response, and THE Platform SHALL NOT store the Watermark_Key in the database or logs.
13. IF a Watermark_Key is shorter than 8 characters, THEN THE API SHALL reject the request with HTTP 422.
14. IF the recovery rate on the reference corpus falls below 95 percent for the default Attack_Profile, THEN THE Robustness_Suite SHALL fail the CI_Pipeline.

### Requirement 9: Audio format extensibility

**User Story:** As a developer, I want a pluggable format layer, so that MP3 and other formats can be added without changing watermark algorithms.

#### Acceptance Criteria

1. THE Embedder and THE Extractor SHALL operate on PCM sample arrays and sample-rate metadata only, and SHALL NOT depend on any container format.
2. THE Audio_Format_Handler interface SHALL define: detect, decode to PCM, and encode from PCM with the original format parameters.
3. THE Format_Registry SHALL detect the format from file content and not only from the file extension.
4. THE Platform SHALL provide a WAV Audio_Format_Handler that preserves the sample rate, channel count, and bit depth.
5. WHEN a user submits a file in a format that has no registered Audio_Format_Handler, THE API SHALL return HTTP 415 and list the supported formats.
6. THE API SHALL expose the list of supported input and output formats through an endpoint.
7. WHEN a new Audio_Format_Handler is added to the Format_Registry, THE Platform SHALL support that format without changes to the Embedder, Extractor, Job model, or API routes.
8. WHERE a format is lossy (for example MP3), THE Audio_Format_Handler SHALL declare itself as lossy, and THE Embedder SHALL apply the lossy-tolerant strength preset for that format.
9. THE Platform SHALL document the steps to add a format in a developer guide, and SHALL include a test that registers a dummy handler to prove that the Embedder and Extractor are unchanged.
10. THE Platform SHALL document, for each format, whether the output is re-encoded and what quality loss that causes.

### Requirement 10: Infrastructure as Code on AWS

**User Story:** As an operator, I want the whole AWS environment defined as Terraform code with one command to create and one to destroy it, so that setup is repeatable and not hand-built.

#### Acceptance Criteria

1. THE IaC_Stack SHALL provision, per Environment, ECS Fargate services for the API and the Worker behind an Application Load Balancer, Amazon RDS for PostgreSQL, Amazon ElastiCache for Redis, an S3 bucket, Amazon ECR repositories, a VPC with subnets and security groups, AWS Secrets Manager entries, CloudWatch log groups, and CloudWatch alarms.
2. THE IaC_Stack SHALL read every Environment-specific value (name, region, sizes, domain) from variable files.
3. WHEN an operator runs the documented deploy command with an Environment name, THE IaC_Stack SHALL create or update all resources for that Environment.
4. WHEN an operator runs the documented destroy command, THE IaC_Stack SHALL remove all resources of that Environment, except resources marked as protected in `prod`.
5. THE IaC_Stack SHALL store its state in an encrypted S3 backend with state locking.
6. THE IaC_Stack SHALL create secrets in AWS Secrets Manager and SHALL NOT write secret values to state outputs, logs, or version control.
7. THE IaC_Stack SHALL apply least-privilege IAM roles so that the API and the Worker can access only their own database, Redis_Service, and Object_Store prefix. Requirement 18.24 covers this criterion through IaC checks, because the Local_Emulator cannot enforce IAM.
8. WHEN a pull request changes IaC files, THE CI_Pipeline SHALL run format check, validation, static security scan, and a plan, and SHALL post the plan summary on the pull request.
9. WHEN a commit is merged to the main branch, THE CI_Pipeline SHALL deploy to `dev` automatically, and SHALL require a manual approval before deploying to `staging` or `prod`.
10. THE CI_Pipeline SHALL authenticate to AWS through GitHub OpenID Connect with short-lived credentials and SHALL NOT store long-lived AWS keys as repository secrets.
11. THE IaC_Stack SHALL tag every resource with Environment, project, and owner.
12. WHERE the Environment is `prod`, THE IaC_Stack SHALL enable automated database backups with at least 7 days of retention, deletion protection, and encryption at rest.
13. THE Worker service SHALL scale on queue depth through Application Auto Scaling, using the Redis queue length published as a CloudWatch metric, with a configurable minimum and maximum task count.
14. THE Platform SHALL provide one documented command that starts the full local stack, and one documented command that deploys `dev`, each in 5 steps or fewer in the README.
15. THE Platform SHALL document the monthly cost estimate per Environment.
16. THE IaC_Stack SHALL remain compatible with OpenTofu, and THE Platform SHALL use no Terraform feature that OpenTofu lacks.
17. WHERE the Environment is `prod`, THE IaC_Stack SHALL provision the Redis_Service as a Multi-AZ Amazon ElastiCache replication group with automatic failover enabled.
18. WHERE the Environment is `prod`, THE IaC_Stack SHALL enable the persistence option that the selected ElastiCache engine and node type support (append-only file or snapshots), and SHALL document the option that was applied.
19. WHERE the Environment is `dev` or `staging`, THE IaC_Stack SHALL accept a single-node Redis_Service.
20. WHEN the local stack runs through `docker-compose.yml`, THE Platform SHALL accept a single-node Redis container without persistence.
21. IF the `prod` configuration sets a single-node or non-failover Redis_Service, THEN THE IaC_Stack SHALL fail validation with a message that names the setting.
22. THE IaC_Stack SHALL contain no hard-coded Environment-specific value in resource definitions.

### Requirement 11: Mobile app (Flutter)

**User Story:** As a user, I want a mobile app to sign in, pick audio and a watermark, and view results, so that I can use the service from my phone.

#### Acceptance Criteria

1. THE Mobile_App SHALL be a single Flutter codebase that builds for Android and iOS.
2. THE Mobile_App SHALL generate its API client from the API's OpenAPI schema, and the CI_Pipeline SHALL fail WHEN the committed generated client differs from the client generated from the current schema.
3. WHEN a user chooses an audio file and a Payload, THE Mobile_App SHALL request the capacity estimate, show whether the Payload fits and the minimum audio duration needed, and enable the embed action only WHEN the Payload fits.
4. WHEN a Payload fits, THE Mobile_App SHALL upload the files to the pre-signed URLs, create an embed Job, and show Job progress.
5. WHEN a Payload does not fit, THE Mobile_App SHALL offer these choices: a longer audio file, a lower image mode or smaller image, a different Robustness_Profile, or Reference_Mode.
6. WHEN a Job finishes, THE Mobile_App SHALL let the user download or share the watermarked audio.
7. WHEN a user selects an audio file for extraction, THE Mobile_App SHALL create an extract Job and display the Payload (text, image, or stored image in Reference_Mode), the verification status, and the BER.
8. THE Mobile_App SHALL show a list of the user's previous Jobs with status and creation time.
9. IF a request fails, THEN THE Mobile_App SHALL show the API's error message and offer a retry.
10. IF the device has no network connection, THEN THE Mobile_App SHALL show an offline notice and SHALL NOT discard the user's inputs.
11. THE Mobile_App SHALL read the API base URL and Auth0 settings from build-time configuration per Environment (flavours), with no secret value in the app bundle.
12. THE Mobile_App SHALL pass `flutter analyze` with no issues and contain unit tests for state management and API error mapping, and widget tests for sign-in, upload, capacity, and result screens.
13. WHEN a pull request changes files under `mobile/`, THE CI_Pipeline SHALL run format check, analyze, and tests, and build an Android debug artifact.
14. THE Mobile_App SHALL support light and dark themes and screen-reader labels on all interactive elements.

### Requirement 12: Documentation

**User Story:** As a new contributor or operator, I want complete and current documentation, so that I can run, change, and operate the Platform without asking the original author.

#### Acceptance Criteria

1. THE README SHALL describe the purpose, architecture overview, prerequisites, quick start for local development, how to run tests, and links to all other documents.
2. THE Platform SHALL publish an architecture document with a component diagram and the data flow of an embed Job and an extract Job.
3. THE API SHALL generate an OpenAPI 3 schema from the FastAPI application and serve it, and THE CI_Pipeline SHALL fail WHEN the committed schema differs from the generated schema.
4. THE Platform SHALL keep Architecture Decision Records (ADRs) in `docs/adr/`, with one ADR for each decision in the Open Decisions section, resolved or open once resolved, and one for the monorepo layout.
5. THE Platform SHALL provide runbooks for deploy, rollback, rotating secrets, restoring the database from backup, scaling the Worker, and diagnosing a failed Job.
6. THE Platform SHALL document the watermark algorithm, header format, ECC parameters, threat model, measured robustness results, and the measured Net_Bit_Rate of each Robustness_Profile.
7. THE Platform SHALL provide a developer guide for adding an audio format and a watermark algorithm version.
8. WHEN a pull request changes the API behaviour, THE CI_Pipeline SHALL run a documentation link check, and the pull request template SHALL ask whether docs were updated.
9. THE Platform SHALL provide a `CONTRIBUTING.md` file with the commit, branch, review, and lint rules.
10. THE Platform SHALL remove or replace documentation that describes GitLab CI, Firebase, RabbitMQ, Django, or Django REST Framework setup.
11. THE Platform SHALL document the trade-offs of Reference_Mode and the capacity table of Requirement 16.

### Requirement 13: Monorepo structure

**User Story:** As a maintainer, I want one repository with clear boundaries, so that backend, infrastructure, and mobile changes can ship together and be reviewed together.

#### Acceptance Criteria

1. THE Monorepo SHALL have these top-level directories: `backend/`, `infra/`, `mobile/`, `docs/`, `.github/`, and `scripts/`.
2. THE `backend/` directory SHALL contain the Core_Library (`watermark_core/`), the API package, the Worker package, the Alembic migrations, backend tests, Dockerfiles, `requirements*.txt` files, and the compose file or a reference to the root compose file.
3. THE `infra/` directory SHALL contain reusable Terraform modules in `infra/modules/` and per-Environment configuration in `infra/envs/<env>/`.
4. THE `mobile/` directory SHALL contain the Flutter project.
5. THE `docs/` directory SHALL contain architecture documents, ADRs, runbooks, and the OpenAPI schema.
6. THE `sample/` data SHALL move to a location under `backend/` that tests reference.
7. THE Platform SHALL provide a `CODEOWNERS` file that maps each top-level directory to its reviewers.
8. THE Platform SHALL start with a new initial Alembic migration and SHALL NOT migrate data or schema history from the previous project.
9. THE Monorepo SHALL run a short list of setup commands from the repository root through a task runner (for example `make` or `just`) for: local up, test, lint, schema generation, migrate, and deploy.
10. THE Monorepo SHALL track large sample files with Git LFS.
11. THE Platform SHALL document the repository size limit and the file size above which a sample file is tracked with Git LFS.

### Requirement 14: Continuous integration with GitHub Actions

**User Story:** As a maintainer, I want fast, path-aware CI on GitHub, so that every change is checked and releases are automatic.

#### Acceptance Criteria

1. THE CI_Pipeline SHALL contain separate workflows for backend, infra, mobile, docs, and security.
2. WHEN a pull request changes only files under one top-level directory, THE CI_Pipeline SHALL run only the workflow for that directory, plus a required summary check that always reports a status.
3. WHEN a pull request changes files under `backend/`, THE CI_Pipeline SHALL run unit tests, the Robustness_Suite smoke subset, the lint checks of Requirement 17, an OpenAPI schema drift check, an Alembic migration check, and a container image build.
4. THE CI_Pipeline SHALL run backend tests against real PostgreSQL and Redis service containers and the Local_Emulator, set up as in Requirement 18.
5. THE CI_Pipeline SHALL cache dependencies for Python, Flutter, and Terraform providers.
6. THE CI_Pipeline SHALL run dependency vulnerability scan, secret scan, container image scan, and CodeQL analysis, and SHALL fail on findings above a documented severity.
7. WHEN a commit is merged to main, THE CI_Pipeline SHALL build and push versioned container images to Amazon ECR, tagged with the commit SHA.
8. WHEN a version tag is pushed, THE CI_Pipeline SHALL create a GitHub release with release notes, and SHALL build mobile release artifacts.
9. THE repository SHALL delete `.gitlab-ci.yml`, and the Platform SHALL ensure that no document or script refers to it.
10. THE CI_Pipeline SHALL pin third-party actions to full commit SHAs, and Dependabot SHALL update GitHub Actions, Python, Docker, Flutter (pub), and Terraform provider dependencies.
11. THE `main` branch SHALL require the summary check and one review before merge, and the Platform SHALL document that setting.
12. THE CI_Pipeline SHALL grant each workflow the minimum `permissions` it needs.

### Requirement 15: Observability and operations

**User Story:** As an operator, I want metrics and alarms, so that I find problems before users do.

#### Acceptance Criteria

1. THE API SHALL expose request count, latency, and error rate metrics, and THE Worker SHALL expose Job count by status and Job duration.
2. THE IaC_Stack SHALL create CloudWatch alarms for API 5xx rate, Job failure rate, queue depth over a configured threshold, database CPU and storage, Redis_Service memory, and Worker task restart loops.
3. WHEN an alarm fires, THE IaC_Stack SHALL send a notification to a configured address or channel through Amazon SNS.
4. THE API SHALL return an `X-Request-ID` header on each response and include the same value in logs.
5. THE API SHALL apply a rate limit per authenticated user, counted in the Redis_Service, configurable, with a default of 60 requests per minute.
6. THE API SHALL apply a rate limit to each anonymous request, keyed by client IP address or client identifier and counted in the Redis_Service, configurable, with a default of 60 requests per minute. THE API SHALL exempt from this limit, and never return HTTP 429 for, each path listed in the configurable `RATE_LIMIT_EXEMPT_PATHS` setting, whose default is `/health/live,/health/ready` (the unauthenticated liveness and readiness endpoints of Requirement 3.1). The OpenAPI endpoint is not exempt and remains rate limited.
7. IF a rate limit of criterion 5 or 6 is exceeded, THEN THE API SHALL return HTTP 429.

### Requirement 16: Capacity-based image size and Reference_Mode

**User Story:** As a content owner, I want to embed images of different sizes and know in advance whether an image fits my audio, so that I do not waste time on uploads that fail.

#### Acceptance Criteria

1. THE Platform SHALL provide at least three Robustness_Profiles, and each Robustness_Profile SHALL define a Net_Bit_Rate, embedding strength, spreading factor, and ECC rate.
2. THE Platform SHALL treat a Net_Bit_Rate of roughly 50 to 200 bits per second of audio for robust, error-corrected embedding as an assumption, and SHALL replace the configured Net_Bit_Rate of each Robustness_Profile with the value measured by the Robustness_Suite benchmark.
3. THE Capacity_Estimator SHALL compute capacity in bits as the audio duration multiplied by the Net_Bit_Rate of the chosen Robustness_Profile, minus the header and Integrity_Tag overhead, rounded down.
4. THE Capacity_Estimator SHALL compute the bits that a Payload needs after compression, and the minimum audio duration in seconds that the Payload needs for the chosen Robustness_Profile.
5. THE API SHALL provide a capacity estimate endpoint that accepts audio duration or the storage key of an uploaded audio file, a Robustness_Profile, and a Payload description (type, and for images: width, height, and image mode; for text: byte length), and returns capacity in bits, required bits, a fits flag, and the minimum audio duration in seconds.
6. WHEN a Job is created, THE API SHALL include capacity, required bits, and the fits flag in the response.
7. IF the required bits exceed the capacity, THEN THE API SHALL reject the Job with HTTP 422, the error code `insufficient_capacity`, and a message that states the minimum audio duration needed and the audio duration provided.
8. THE Worker SHALL repeat the capacity check on the actual decoded audio before embedding, and SHALL fail the Job with the error code `insufficient_capacity` WHEN the decoded duration is below the minimum.
9. THE Payload_Compressor SHALL pack an image losslessly in the image mode that the user selected (1-bit, reduced palette of up to 256 colours, or 8-bit greyscale) before ECC is applied.
10. FOR ALL images in a supported image mode, THE Payload_Compressor SHALL satisfy decompress(compress(image)) equals image (round-trip property).
11. THE API SHALL reject an image whose width or height exceeds the configured maximum dimension, with HTTP 422, and the maximum dimension SHALL default to 512 by 512 pixels.
12. THE API SHALL reject an image upload that exceeds the configured maximum image size with HTTP 413, and the maximum SHALL default to 5 MB.
13. WHERE Reference_Mode is selected, THE API SHALL store the full-resolution image in the Object_Store under the owner's prefix, generate a Reference_ID, and embed only the Reference_ID through the Watermark_Codec.
14. WHERE Reference_Mode is selected, THE API SHALL accept images up to a separate configurable maximum size that defaults to 25 MB, and SHALL apply no maximum pixel dimension below the decoder's safe limit.
15. WHEN an extract Job returns a Reference_ID with the status `verified`, THE API SHALL return a time-limited download URL for the stored image.
16. IF an extract Job returns a Reference_ID with a status other than `verified`, THEN THE API SHALL NOT return the stored image.
17. THE API SHALL keep Reference_Mode images for a configurable retention period that defaults to 365 days, and SHALL delete a stored image WHEN the owner requests deletion.
18. THE Platform SHALL document that extraction in Reference_Mode requires the Platform, and that an image embedded directly can be extracted without a stored copy.
19. THE Platform SHALL document the capacity assumption, an approximate capacity table per Robustness_Profile and audio duration, and example sizes. For example, an uncompressed 1-bit 64 by 64 image holds 4,096 bits, and at 100 bits per second needs about 41 seconds before overhead.
20. WHEN the Robustness_Suite benchmark is run, THE Robustness_Suite SHALL report measured Net_Bit_Rate and recovery rate per Robustness_Profile.

### Requirement 17: Backend stack, framework-free core, and tooling

**User Story:** As a developer, I want the watermark logic separate from the web and queue frameworks and a modern, typed API stack, so that I can test and reuse the logic and maintain the service with less code.

#### Acceptance Criteria

1. THE Core_Library SHALL contain the Watermark_Codec, Payload_Compressor, Embedder, Extractor, Algorithm_Registry, Format_Registry, Audio_Format_Handlers, and Capacity_Estimator.
2. THE Core_Library SHALL NOT import FastAPI, Pydantic, SQLAlchemy, Celery, or boto3, and a CI test SHALL fail WHEN an import of those packages appears in the Core_Library.
3. THE API and THE Worker SHALL both depend on the Core_Library and SHALL contain no copy of watermark logic.
4. THE API SHALL be a FastAPI application that validates request and response bodies with Pydantic models.
5. THE API SHALL return validation failures as HTTP 422 with field-level details.
6. THE API SHALL access PostgreSQL through SQLAlchemy 2 and SHALL define schema changes as Alembic migrations.
7. THE CI_Pipeline SHALL fail WHEN `alembic check` reports a difference between the SQLAlchemy models and the migrations, and WHEN migrations do not apply to an empty PostgreSQL database.
8. THE Worker SHALL run CPU-bound Embedder and Extractor work as Celery tasks on the Redis_Service, and THE API SHALL NOT run signal processing in the request process.
9. THE API SHALL pass only identifiers to Celery tasks, as required by Requirement 3.6.
10. THE Platform SHALL provide no replacement for the Django admin.
11. THE Platform SHALL contain no Django, Django REST Framework, RabbitMQ, or Firebase code, dependency, configuration, credential, or documentation, other than the removal notes in the ADRs.
12. THE `requirements*.txt` files SHALL pin exact versions and SHALL be split into subsets for the Core_Library, the API, the Worker, and linting.
13. THE CI_Pipeline SHALL run `ruff format --check` and `ruff check` over `backend/`, as an explicit new tool.
14. THE CI_Pipeline SHALL run pylint over the Core_Library, the API (with the `pylint_pydantic` plugin), and the Worker (with the `pylint_celery` plugin), and the new code SHALL be pylint-clean under the repository settings.
15. THE CI_Pipeline SHALL run the backend tests with `pytest`, including the existing embedder tests ported to the Core_Library.

### Requirement 18: Local development environment

**User Story:** As a developer, I want to start the whole Platform on my machine with one command, so that I can develop and test against realistic services without an AWS account or committed credentials.

#### Acceptance Criteria

1. WHEN a developer runs the documented `make` target for the Local_Stack, THE Platform SHALL start PostgreSQL, Redis_Service, the Local_Emulator, the Init_Service, the migration step, the API, and the Worker through the Container_Runtime.
2. THE Platform SHALL provide a compose override file for development that bind-mounts the source code into the API and the Worker containers and enables code reload.
3. THE compose files SHALL run under Podman 6.x on Windows (Podman machine with the docker-compose provider) and under Docker.
4. THE Platform SHALL build the Local_Emulator image from the vendor Linux package with a Dockerfile in the repository, because no prebuilt image exists.
5. THE Dockerfile for the Local_Emulator SHALL install the latest release of the Local_Emulator and SHALL NOT pin its version.
6. THE Platform SHALL publish the Local_Emulator port on 127.0.0.1 only and SHALL NOT publish it on all interfaces.
7. WHERE the Local_Emulator runs with authentication off (`-a off`) and static test keys, THE Platform SHALL bind the port to loopback only.
8. WHEN the Local_Emulator starts, THE Platform SHALL mount the Emulator_State_Folder read-only into every container that talks to the Local_Emulator and SHALL set `AWS_CA_BUNDLE` in those containers to the CA file in that folder.
9. THE Platform SHALL exclude the Emulator_State_Folder contents, the emulator CA, and the emulator credentials from version control.
10. THE Platform SHALL set `EMULATOR_TELEMETRY=off` for the Local_Emulator in the compose files and in the CI_Pipeline.
11. WHEN the Local_Emulator starts, THE Init_Service SHALL create the bucket and a lifecycle Expiration rule with a Days value and a Prefix filter, because the Local_Emulator keeps state in memory only.
12. WHEN the Init_Service fails, THE Platform SHALL keep the API and the Worker from starting.
13. THE Settings_Loader SHALL read an Internal_Storage_Endpoint and a Public_Storage_Endpoint from configuration.
14. THE API SHALL use the Internal_Storage_Endpoint for its own S3 calls and the Public_Storage_Endpoint when it signs pre-signed URLs for clients.
15. THE Platform SHALL provide a `.env.example` file with safe local values and placeholders for the Dev_Tenant issuer, audience, JWKS location, and Mobile_App client settings.
16. THE Platform SHALL read Dev_Tenant credentials from an uncommitted `.env` file and SHALL NOT commit them.
17. THE Local_Stack SHALL validate tokens against the Dev_Tenant through the configuration-driven verification of Requirement 3.7, with no mock token issuer.
18. WHILE the Local_Stack runs, THE Local_Stack SHALL require internet access to reach the Dev_Tenant.
19. THE integration test suite and THE CI_Pipeline SHALL use the same Local_Emulator image build, bucket setup, and lifecycle rule setup as the Local_Stack.
20. THE Local_Stack and THE CI_Pipeline SHALL use the same API and Worker container images as production, and SHALL differ only in Local_Emulator settings and Dev_Tenant settings.
21. THE README SHALL document the local quick start, Podman notes for Windows, and these known gaps: no CORS on pre-signed URLs, no verified retention deletion, no IAM or bucket policy enforcement, and in-memory state.
22. THE Platform SHALL document that a browser upload client against the Local_Emulator is out of scope, because every pre-signed URL request combined with bucket CORS rules fails in the Local_Emulator.
23. THE Platform SHALL document the steps to trust the Local_Emulator CA on a phone or simulator for Mobile_App testing, and the risk of installing a CA that is regenerated on every start.
24. THE Platform SHALL cover retention deletion (Requirement 4.9) and IAM least privilege (Requirement 10.7) through IaC checks and not through local tests, because the Local_Emulator does not demonstrably delete expired objects and never denies requests signed with its own keys.
25. WHEN the Init_Service creates the lifecycle rule, THE Platform SHALL verify that the Local_Emulator stores the rule and stamps `x-amz-expiration` on new objects.

## Open Decisions and Options

### Decision status

| Decision | Topic | Status |
|---|---|---|
| A | Cloud provider and runtime | Resolved: AWS ECS Fargate |
| B | IaC tool | Resolved: Terraform (OpenTofu compatible) |
| C | Identity provider | Resolved: Auth0; Firebase removed |
| D | Watermark algorithm | Resolved: keyed spread-spectrum default; legacy selectable; QIM optional |
| E | Message broker and cache | Resolved: Redis only; RabbitMQ removed |
| F | Repository layout | Resolved: monorepo as proposed |
| G | API framework and data access | Resolved: FastAPI, SQLAlchemy 2, Alembic, Celery |
| H | Image size policy | Resolved: capacity-based limit, compression, safety caps, Reference_Mode |
| I | Redis durability and Celery delivery settings | Resolved: Multi-AZ ElastiCache in prod; late acknowledgement and idempotent tasks |
| J | Local development stack | Resolved: AWS Emulator replaces MinIO; Podman or Docker; shared Auth0 Dev_Tenant; no mock issuer |

Each decision needs an ADR before implementation of the affected requirements (Requirement 12.4).

### Resolved decisions

**Decision A (Requirements 4, 10, 15): AWS ECS Fargate.** Chosen for managed PostgreSQL (RDS), Redis (ElastiCache), S3, and queue-based worker scaling. Rejected: Cloud Run, Azure Container Apps, Kubernetes, and a single VM. Consequence: the Worker runs as long-lived Fargate tasks, and Requirement 10.13 supplies the queue-depth metric because Redis lists have no native autoscaling signal.

**Decision B (Requirements 10, 13, 14): Terraform.** Replaces the earlier OpenTofu recommendation. OpenTofu remains a compatible drop-in, and Requirement 10.16 keeps the code compatible. Rejected: Pulumi and AWS CDK.

**Decision C (Requirements 3, 11): Auth0.** The API validates standard OIDC JWTs against the Auth0 JWKS endpoint, with all issuer details in configuration. Firebase Auth and Firebase Storage are removed. Rejected: Cognito, Keycloak, Clerk, and Supabase Auth.

**Decision E (Requirements 2, 10): Redis only.** Redis (ElastiCache) serves as Celery broker, result backend, and rate-limit store. RabbitMQ is removed. Job status lives in PostgreSQL (Requirement 5.2), so the Redis result backend holds only short-lived task state.

**Decision G (Requirements 13, 14, 17): FastAPI stack.**

| Concern | Choice |
|---|---|
| Web framework | FastAPI with Pydantic validation and generated OpenAPI |
| Database | PostgreSQL through SQLAlchemy 2 |
| Migrations | Alembic |
| Background work | Celery on Redis for CPU-bound DSP |
| Shared logic | Framework-free `watermark_core` package |
| Admin UI | Django admin is not replaced |
| Lint | pylint (kept) plus ruff for format and lint (added) |

**Decision H (Requirement 16): Capacity-based image size.**

| Option | Strengths | Weaknesses |
|---|---|---|
| Fixed maximum (previous 64 by 64) | Simple | Arbitrary; wastes long audio; blocks larger images |
| Capacity-based limit with compression (chosen) | Limit matches the audio and profile; user learns the minimum duration | Large images need long audio at 50 to 200 bits per second |
| Reference_Mode (chosen as an option) | Any image size; tiny payload; more robust | Extraction needs the service; images stored server-side and subject to retention |

The 512 by 512 default is a safety cap on decoder work and upload size. It is not a capacity guarantee, since a 512 by 512 1-bit image holds 262,144 bits and needs about 2,600 seconds of audio at 100 bits per second before compression.

**Decision D (Requirements 6, 7, 8, 16): keyed spread-spectrum default.** The keyed spread-spectrum algorithm with ECC, a synchronisation pattern, and a keyed Integrity_Tag is the default. The legacy additive DWT algorithm stays selectable and is not the default. The QIM variant is built only if benchmarks justify it (Requirement 6.20). Details of the options considered follow.

#### Decision D: Watermark algorithm (affects Requirements 6, 7, 8, 16)

| Option | Strengths | Weaknesses |
|---|---|---|
| Keep additive DWT (current) | Already written | Non-blind; weak key; no ECC; fragile to compression |
| DWT-DCT with quantisation index modulation (QIM) and ECC | Blind extraction; good balance of robustness and quality; well studied | Needs tuning of quantisation step and band choice |
| Spread-spectrum (keyed pseudo-noise) in DWT or STFT domain with ECC | Strong against compression and noise; naturally keyed; supports repeated copies and synchronisation | Lower capacity; needs synchronisation search |
| Echo hiding | Survives some resampling | Audible at higher capacity; weaker against filtering |
| Neural watermarking (for example AudioSeal style) | Most robust to heavy edits | Needs a model, GPU or heavy CPU, and training data; hard to explain and audit |

Resolution: keyed spread-spectrum in a DWT/STFT band with a repetition and ECC layer (for example Reed-Solomon or BCH), a synchronisation pattern, and an HMAC Integrity_Tag, behind the Algorithm_Registry. The QIM variant is an optional candidate that the Robustness_Suite adds only with measured justification. The measured Net_Bit_Rate of the chosen algorithm replaces the 50 to 200 bits per second assumption (Requirement 16.2).

#### Decision F: Repository layout (Requirement 13)

Resolution: confirmed as proposed. Layout:

```
/
  backend/        watermark_core/, api/, worker/, alembic/, tests/, Dockerfiles, requirements
  infra/          modules/, envs/dev|staging|prod/ (Terraform)
  mobile/         Flutter app
  docs/           architecture, adr/, runbooks/, openapi.yaml
  scripts/        helper scripts
  .github/        workflows/ (backend, infra, mobile, docs, security), CODEOWNERS, dependabot.yml
  Makefile        task runner
  README.md
```

Alternative: separate repositories per concern. This gives independent release cycles and permissions but loses atomic changes across API, client, and infrastructure. Resolution: the single monorepo above, with path-filtered workflows (Requirement 14.2).

#### Decision J: Local development stack (Requirements 2, 3, 4, 14, 18)

Resolution: the Local_Emulator (latest release, built from the vendor Linux package) replaces MinIO, which is archived and publishes no images. The Container_Runtime is Podman 6.x or Docker. Local authentication uses the shared Auth0 Dev_Tenant, with no mock issuer. A compatibility check against release v1.0.1036 found: pre-signed PUT and GET work; a lifecycle Expiration rule is stored and stamps `x-amz-expiration`, but expired objects are not demonstrably deleted; every pre-signed URL request combined with bucket CORS rules fails; the Local_Emulator never denies requests signed with its own keys. Consequences: local scope is the Flutter native client only, and retention deletion and IAM least privilege are covered by IaC checks. Requirement 18 records the constraints.

#### Decision I: Redis durability and Celery delivery settings (Requirements 2, 5, 10)

Redis as broker can lose queued tasks on a node failure or failover. Options: ElastiCache Multi-AZ with automatic failover and Celery late acknowledgement (`acks_late`) with idempotent tasks, or a single node in `dev` with the same Celery settings. Resolution: the durable option is mandatory in `prod`. That means Multi-AZ ElastiCache with automatic failover and persistence where supported (Requirements 10.17, 10.18, 10.21), plus Celery late acknowledgement, idempotent tasks, and a visibility timeout longer than the longest Job (Requirements 5.12 to 5.14). Single-node Redis is acceptable in `dev`, `staging`, and local Compose (Requirements 10.19, 10.20). Requirement 5.11 keeps Jobs from staying in `started` after a loss.
