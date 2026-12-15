# ADR-0009: Redis durability and Celery delivery settings (Decision I)

Status: Accepted

## Context

Redis as a broker can lose queued tasks on a node failure or failover. With the Redis broker, a
task that is not acknowledged within the visibility timeout is delivered again, so a task can run
more than once.

## Decision

- In `prod`, use a Multi-AZ ElastiCache replication group with automatic failover, and the
  persistence option the engine and node type support. ElastiCache for Redis offers daily RDB
  snapshots and no append-only file, so `prod` keeps 7 days of snapshots.
- A `prod` configuration with a single node or without failover fails Terraform validation with a
  message that names the setting.
- In `dev`, `staging`, and the local Compose stack, a single node without persistence is accepted.
- Celery runs with `task_acks_late`, `task_reject_on_worker_lost`, and a visibility timeout longer
  than the longest Job.
- Tasks are idempotent. Status changes are compare-and-set updates, and the result object key is
  derived from `job_id`, so a repeated run writes the same object and one final status.
- A reaper marks Jobs stuck in `started` longer than `JOB_TIMEOUT_SECONDS` as `failed` with code
  `timeout`.

## Alternatives considered

- Single-node Redis everywhere: simplest, but loses queued work on failure in `prod`.
- Move the broker to SQS: durable, but a different transport to learn and test (see ADR-0005).

## Consequences

- A lost task is recovered by redelivery or by the reaper. No Job stays in `started` for ever.
- `prod` Redis costs about twice as much as a single node.

Related requirements: 2, 5.11 to 5.15, 10.17 to 10.21.
