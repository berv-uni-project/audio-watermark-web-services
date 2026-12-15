# ADR-0010: Local development stack (Decision J)

Status: Accepted

## Context

Developers need the whole platform on one machine without an AWS account and without committed
credentials. MinIO Community Edition is archived and publishes no images.

## Decision

- Local S3 is the Local_Emulator (AWS Emulator). `backend/emulator/Dockerfile` installs the latest
  vendor Linux package and does not pin a version, because no prebuilt image exists.
- The Container_Runtime is Podman 6.x (on Windows, a Podman machine with the docker-compose
  provider) or Docker. The same compose files run on both.
- Local authentication uses the shared Auth0 Dev_Tenant over the internet. There is no mock issuer.
- The emulator port is published on `127.0.0.1` only. Authentication mode `off` with static test
  keys is acceptable only because of this binding. Telemetry is off.
- The emulator writes a new CA and new credentials on every start into the Emulator_State_Folder
  (`~/.aws/emulator/<port>/`). Containers mount it read-only and set `AWS_CA_BUNDLE`.
- An Init_Service creates the bucket and a lifecycle Expiration rule on every start, and checks that
  the rule is stored and that new objects carry `x-amz-expiration`.
- The API and the Worker use an internal storage endpoint for their own S3 calls and a public
  storage endpoint when signing URLs for clients.
- CI uses the same emulator build, Init_Service, and compose files as the local stack.

A compatibility check against release v1.0.1036 found: pre-signed PUT and GET work; a lifecycle
rule is stored and stamps `x-amz-expiration`, but expired objects are not demonstrably deleted;
every pre-signed URL request combined with bucket CORS rules fails; the emulator never denies
requests signed with its own keys.

## Consequences

- Local scope is the native Flutter client. A browser upload client against the emulator is out of
  scope.
- Retention deletion and IAM least privilege are covered by IaC checks, not local tests.
- State is in memory, so every emulator restart loses objects, and `api` and `worker` must restart
  to read the new CA and credentials (`make emulator-restart`).
- Because the emulator is not version-pinned, an emulator release can break the build. A failing
  build is the signal to adjust the Dockerfile.

Related requirements: 2, 3, 4, 14, 18.
