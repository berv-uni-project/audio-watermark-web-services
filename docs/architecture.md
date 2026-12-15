# Architecture

This document describes the components of the platform, the data flow of an embed Job and an
extract Job, the local stack, the monthly cost per Environment, the repository size rules, and the
branch protection setting. Decisions and their alternatives are in [docs/adr](adr/README.md).

## Design in one paragraph

All watermark logic lives in `backend/watermark_core`, a library that imports no web, database,
queue, or cloud package. The API (FastAPI) and the Worker (Celery) are thin shells around it. The
API validates requests and tokens, signs S3 URLs, and enqueues work. The Worker does the signal
processing. PostgreSQL holds Job status. Redis carries the queue, short-lived task state, rate-limit
counters, and the short-lived watermark key entry. Files go directly between the client and S3
through pre-signed URLs, so large audio never passes through the API process.

## Component diagram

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

| Component | Location | Role |
|---|---|---|
| `watermark_core` | `backend/watermark_core/` | Codec, compressor, embedder, extractor, algorithm and format registries, capacity estimator, key derivation. Raises typed errors. |
| API | `backend/api/` | Auth (JWT against the JWKS), upload URLs, capacity estimate, Job creation and status, rate limiting, health, metrics. |
| Worker | `backend/worker/` | Celery tasks `run_embed` and `run_extract`, retry, reaper, health check. |
| Migrations | `backend/alembic/` | Alembic history, starting from a new initial migration. |
| Infrastructure | `infra/` | Terraform modules, root stack, per-Environment variables. |
| Mobile app | `mobile/` | Flutter client generated from `docs/openapi.yaml`. |

The API passes only `job_id` and `owner_id` to Celery. It never passes a token.

## Embed Job data flow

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

Notes:

- The `Idempotency-Key` header and the unique constraint `(owner_id, idempotency_key)` make a repeated
  request return the first Job.
- The watermark key reaches the Worker through a short-lived Redis entry keyed by `job_id`. It is
  deleted when the Job ends and never reaches PostgreSQL or the logs.
- `CAS` is a compare-and-set `UPDATE ... WHERE status = <expected>`. Together with `acks_late` and a
  result key derived from `job_id`, a repeated delivery produces one result and one final status.

## Extract Job data flow

```mermaid
sequenceDiagram
  participant M as Mobile_App
  participant A as API
  participant S as S3
  participant R as Redis
  participant W as Worker
  participant D as PostgreSQL
  M->>A: POST /uploads, then PUT audio to S3
  M->>A: POST /jobs (type extract, watermark key)
  A->>D: insert Job (queued)
  A->>R: enqueue(job_id, owner_id)
  W->>D: CAS queued to started
  W->>S: get audio
  W->>W: decode, search sync pattern, combine copies, ECC, check tag
  alt payload is an image
    W->>S: put extracted image
  end
  W->>D: CAS started to finished, status, BER, corrected symbols
  M->>A: GET /jobs/{id}
  A-->>M: status, text or reference id, download URL only if verified
```

The Extractor reports one of three statuses:

| Status | Meaning |
|---|---|
| `verified` | ECC and header are valid and the keyed Integrity_Tag matches. |
| `unverified` | ECC and header are valid but the tag does not match. The payload is not presented as verified. |
| `not_found` | No synchronisation pattern was found, or ECC or the header checksum failed. A wrong key also gives `not_found`. |

For a text Payload the text is stored on the Job. For an image Payload the image is written to S3.
For a `reference` Payload the Reference_ID is stored, and the API returns a download URL for the
stored image only when the status is `verified`.

## Local stack

`make up` starts the stack from `backend/docker-compose.yml` plus the development override.

```mermaid
flowchart LR
  subgraph Host["Developer machine (Podman machine or Docker)"]
    ST[("Emulator_State_Folder<br/>~/.aws/emulator/PORT/<br/>CA + credentials")]
    ENVF[".env (uncommitted)<br/>Dev_Tenant settings"]
    PH["Phone / simulator<br/>Mobile_App"]
  end
  subgraph Compose["Compose network"]
    PG[(postgres)]
    RD[(redis)]
    EM["emulator"]
    INIT["init (one-shot)<br/>bucket + lifecycle rule"]
    MIG["migrate (one-shot)<br/>alembic upgrade head"]
    API[api]
    WK[worker]
  end
  A0["Auth0 Dev_Tenant<br/>(internet)"]

  ENVF -. env .-> API
  EM -- writes --> ST
  ST -. read-only mount .-> INIT
  ST -. read-only mount .-> API
  ST -. read-only mount .-> WK
  EM -- healthy --> INIT
  PG -- healthy --> MIG
  INIT -- completed --> API
  MIG -- completed --> API
  INIT -- completed --> WK
  MIG -- completed --> WK
  RD -- healthy --> API
  RD -- healthy --> WK
  API -- "S3_INTERNAL_ENDPOINT" --> EM
  WK -- "S3_INTERNAL_ENDPOINT" --> EM
  API -- JWKS --> A0
  PH -- "pre-signed URL on S3_PUBLIC_ENDPOINT" --> EM
  PH -- API calls --> API
```

If `init` or `migrate` exits non-zero, `api` and `worker` do not start. The emulator publishes its
port on `127.0.0.1` only. The API uses `S3_INTERNAL_ENDPOINT` for its own S3 calls and
`S3_PUBLIC_ENDPOINT` when signing URLs, because a pre-signed URL embeds the host that signed it.

## Cost estimate

Rough monthly cost per Environment in `us-east-1`, from the sizes in
`infra/envs/<env>/terraform.tfvars`. Assumptions: on-demand list prices, 730 hours per month, x86
Fargate, light traffic, and no data transfer or Auth0 plan cost. AWS prices change and these figures
are estimates to size a budget, not a quote. Check them with the AWS Pricing Calculator before
committing to a budget.

| Item | dev | staging | prod |
|---|---|---|---|
| API tasks | 1 x 0.25 vCPU / 0.5 GB, about $9 | 1 x 0.5 vCPU / 1 GB, about $18 | 2 x 0.5 vCPU / 1 GB, about $36 |
| Worker tasks at the minimum count | 1 x 1 vCPU / 2 GB, about $36 | 1 x 1 vCPU / 2 GB, about $36 | 2 x 2 vCPU / 4 GB, about $146 |
| Application Load Balancer | about $25 | about $25 | about $25 |
| NAT gateways | 1, about $33 | 1, about $33 | 2, about $66 |
| RDS PostgreSQL | db.t4g.micro single AZ, 20 GB, about $14 | db.t4g.small single AZ, 20 GB, about $26 | db.t4g.medium Multi-AZ, 50 GB, about $106 |
| ElastiCache Redis | 1 x cache.t4g.micro, about $12 | 1 x cache.t4g.small, about $23 | 2 x cache.t4g.small Multi-AZ, about $47 |
| S3, ECR, Secrets Manager, CloudWatch logs and alarms | about $10 | about $12 | about $20 |
| **Total at minimum scale** | **about $140** | **about $175** | **about $445** |
| Worker at the maximum count | about $175 (2 tasks) | about $245 (3 tasks) | about $1,020 (10 tasks) |

Notes:

- The NAT gateways, the load balancer, and the database are fixed costs. They dominate `dev` and
  `staging`.
- Worker cost scales with the queue length. The maximum row assumes the Worker runs at its maximum
  count all month, which is an upper bound.
- Run `make destroy ENV=dev` when `dev` is not needed. `destroy` on `prod` removes only the compute
  (services, scaling, alarms), so the data stores keep costing money.
- Data transfer, NAT data processing, and Auth0 are not included. Add them once traffic is known.

## Repository size and Git LFS limits

| Limit | Value | Source |
|---|---|---|
| Single file, hard limit | 100 MiB. GitHub rejects a larger push. | GitHub |
| Single file, warning | 50 MiB | GitHub |
| Repository size target | Keep the repository (with history) under 1 GB. GitHub recommends staying small, and a clone of a large history slows every CI job. | GitHub guidance |
| Files above this size that are not LFS-tracked | Do not commit. Anything above 1 MiB that is not source code belongs in LFS or outside the repository. | This project |

Git LFS rules, defined in `.gitattributes`:

- Audio samples under `backend/tests/data/` with the extensions `.wav`, `.mp3`, `.flac`, and
  `.m4a` are tracked with Git LFS, whatever their size. The `sample1.wav` files are about 21 MB each.
- Images and other small fixtures (JPEG, BMP, PNG, all under 1 MiB) stay in normal Git.
- Run `git lfs install` once per clone. Existing history is not rewritten, so files committed
  before the rule was added remain in normal history.
- To track a new file type, add a line to `.gitattributes` before committing the file. Adding the
  rule after the commit does not move the file into LFS.
- GitHub applies storage and bandwidth quotas to LFS that depend on the plan. Check the current
  quota of the organisation before adding many large samples. Prefer short samples (a few
  seconds) for tests, and generate long audio in the test.

## Branch protection

The `main` branch needs this rule (Settings, Branches, rule for `main`). The setting lives in
GitHub, not in the repository, so a repository administrator applies it once:

1. Require a pull request before merging, with 1 required approval.
2. Require status checks to pass before merging, and select only the check named `summary`.
3. Require branches to be up to date before merging (recommended).
4. Require review from Code Owners once the placeholder teams in `CODEOWNERS` are replaced with real
   GitHub users or teams (recommended).

Select only `summary`, not the individual workflow jobs. The workflows are path-filtered, and a job
that never starts for untouched paths is never reported, which would block the pull request for
ever. The `summary` workflow runs on every pull request, works out which workflows the changed
files require, waits for them, and reports one status. The rationale is in
`.github/workflows/summary.yml`. If a merge queue is enabled later, the `summary` workflow also
needs the `merge_group` trigger.

## Related documents

- [Runbooks](runbooks/README.md): deploy, roll back, rotate secrets, restore the database, scale the
  Worker, diagnose a failed Job.
- [Algorithm, header format, and ECC parameters](algorithm.md).
- [Threat model](threat-model.md).
- [Measured robustness and Net_Bit_Rate](robustness.md).
- [Capacity table and Reference_Mode trade-offs](capacity.md), and [Reference_Mode](reference-mode.md).
- [Audio formats and re-encoding](formats.md).
- [Developer guide](developer-guide.md): add an audio format or an algorithm version.
- [CONTRIBUTING.md](../CONTRIBUTING.md): commit, branch, review, and lint rules.
