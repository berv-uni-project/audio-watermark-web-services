# ADR-0001: AWS ECS Fargate as cloud provider and runtime (Decision A)

Status: Accepted

## Context

The platform needs a web API, CPU-bound background workers, PostgreSQL, Redis, and object storage.
The team is small and does not want to operate servers or a Kubernetes cluster.

## Decision

Run the API and the Worker as container services on AWS ECS Fargate. Use Amazon RDS for
PostgreSQL, Amazon ElastiCache for Redis, S3 for objects, ECR for images, Secrets Manager for
secrets, and CloudWatch for logs and alarms.

## Alternatives considered

- Google Cloud Run: scales to zero, but the Worker needs long-lived consumers of a Redis queue,
  which fits its request-driven model poorly.
- Azure Container Apps: comparable to Fargate, but the rest of the stack (S3 pre-signed URLs,
  ElastiCache) is already AWS-shaped.
- Kubernetes: more control, but the operating cost is not justified for two services.
- A single VM: cheapest, but no managed database, no managed failover, and manual scaling.

## Consequences

- The Worker runs as long-lived Fargate tasks. Redis lists have no native autoscaling signal, so
  the Worker publishes the queue length as a CloudWatch metric and Application Auto Scaling tracks
  it (Requirement 10.13).
- A NAT gateway or VPC endpoints are needed for private tasks to reach ECR, Auth0, and S3. This is
  a fixed monthly cost, listed in the [architecture document](../architecture.md#cost-estimate).
- Local development uses Compose with the same API and Worker images (ADR-0010).

Related requirements: 4, 10, 15.
