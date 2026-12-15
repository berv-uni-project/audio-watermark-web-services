# ADR-0005: Redis only for broker, result backend, and rate limiting (Decision E)

Status: Accepted

## Context

The legacy stack ran Celery on RabbitMQ. Running both a broker and a cache means two stateful
services to provision, secure, and monitor.

## Decision

Use Redis (Amazon ElastiCache) as the Celery broker, the Celery result backend, and the store for
rate-limit counters. RabbitMQ is removed. Job status lives in PostgreSQL (Requirement 5.2), so the
Redis result backend holds only short-lived task state.

## Alternatives considered

- Keep RabbitMQ and add Redis for rate limiting: two services for a small workload.
- Amazon SQS: managed and durable, but Celery's SQS transport is less used and has its own caveats
  with the visibility timeout and long tasks.

## Consequences

- Redis as a broker can lose queued tasks on failure. ADR-0009 sets the durability and delivery
  rules that make this acceptable.
- The watermark key travels to the Worker in a short-lived Redis entry keyed by `job_id`, with a
  TTL, and is deleted when the Job reaches a final state. It is never stored in PostgreSQL or logs.
- RabbitMQ configuration and documentation are removed. Only this note remains.

Related requirements: 2, 5, 10, 15.
