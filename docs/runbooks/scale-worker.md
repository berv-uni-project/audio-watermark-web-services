# Runbook: scale the Worker

The Worker runs as the ECS service `awws-<env>-worker`. Its task count follows the length of the
Redis queue, between a minimum and a maximum that you set per Environment.

## How scaling works

- A small scheduled function (the queue length publisher in the `autoscaling` module) reads the length
  of the Redis list `default` and writes it to the CloudWatch metric `QueueLength` in namespace
  `awws/<env>/Queue`.
- Application Auto Scaling uses target tracking: it keeps *queue length divided by running tasks*
  near `target_queue_length_per_task`.
- Scale-out cooldown is 60 seconds and scale-in cooldown 300 seconds (defaults of the module). The
  long scale-in cooldown protects tasks that are in the middle of a Job.
- The values per Environment are in `infra/envs/<env>/terraform.tfvars`, block `worker`:

| Setting | dev | staging | prod |
|---|---|---|---|
| `min_capacity` | 1 | 1 | 2 |
| `max_capacity` | 2 | 3 | 10 |
| `target_queue_length_per_task` | 5 | 5 | 5 |
| Task size (`cpu` / `memory`) | 1024 / 2048 | 1024 / 2048 | 2048 / 4096 |

These are the values at the time of writing. The variable files are the source of truth.

The queue depth alarm `awws-<env>-queue-depth` fires when more than 100 Jobs wait (default
threshold). It also fires when the metric is missing, because then the publisher stopped and nobody
knows the queue length.

## Check the current state

```bash
aws ecs describe-services --cluster awws-<env> --services awws-<env>-worker \
  --query 'services[0].{desired:desiredCount,running:runningCount,pending:pendingCount}'

aws application-autoscaling describe-scalable-targets --service-namespace ecs \
  --resource-ids service/awws-<env>/awws-<env>-worker

aws cloudwatch get-metric-statistics --namespace awws/<env>/Queue --metric-name QueueLength \
  --dimensions Name=Queue,Value=default --statistics Maximum --period 60 \
  --start-time <UTC-start> --end-time <UTC-end>
```

## The queue is long and the Worker does not grow

1. `running` equals `max_capacity`: the cap is the limit. Go to "Change the limits" below.
2. `running` is below the maximum and the metric is flat or missing: the publisher is broken. Read the
   log group of the publisher function (named after the stack, see the `autoscaling` module). Its
   subnets must reach CloudWatch and Redis.
3. Tasks start and stop in a loop: see the `restart-loop` alarm and the [Job diagnosis](diagnose-failed-job.md).
   More tasks do not help while tasks crash.
4. Tasks run but Jobs stay slow: a Job is CPU-bound signal processing. Look at the CPU and memory use of the
   tasks in Container Insights. If CPU is saturated and memory is not, a larger `cpu` size helps per Job. More tasks only
   help throughput.

## Change the limits (permanent)

Edit `worker.min_capacity`, `worker.max_capacity`, or `worker.target_queue_length_per_task` in
`infra/envs/<env>/terraform.tfvars`, review it in a pull request, and deploy with the normal pipeline
([deploy runbook](deploy.md)). A lower target value scales out earlier.

Sizing hints:

- The maximum is a cost cap. [architecture.md](../architecture.md#cost-estimate) lists the rough monthly cost at the maximum.
- The broker visibility timeout is `JOB_TIMEOUT_SECONDS` plus 300 seconds, so a running Job is not
  redelivered while it is within its allowed time. Raising `JOB_TIMEOUT_SECONDS` raises both.
- Each Worker process reserves one task at a time (prefetch of 1). The Celery concurrency inside a
  container is not set in the code, so it is Celery's default (one process per CPU the container
  sees). Check it in the Worker log at start before you size tasks.
- Redis memory grows with the queue. Watch the `redis-memory` alarm when the queue is long.

## Scale by hand (temporary)

Auto scaling overrides a manual desired count within a few minutes, so change the scalable target
instead of the service:

```bash
aws application-autoscaling register-scalable-target --service-namespace ecs \
  --scalable-dimension ecs:service:DesiredCount \
  --resource-id service/awws-<env>/awws-<env>-worker \
  --min-capacity <n> --max-capacity <m>
```

Terraform resets these on the next apply. Make permanent changes in the variable file. To stop all
processing (for example during a [restore](restore-database.md)), set both values to 0. The module
requires a minimum of 1 in Terraform, so you must restore the old values by hand or by deploying when
you are done.

## Scaling in safely

A scale-in stops a task. The Worker handles SIGTERM with a warm shutdown and a grace period of
`SHUTDOWN_GRACE_SECONDS` (30 seconds by default), and ECS waits for the container's `stopTimeout`.
A Job that does not finish in that time is returned to the queue (late acknowledgement) and runs
again from the start on another task. The result key is derived from the Job id, so the rerun
overwrites the same object.

## Local stack

The local stack runs one Worker, and the queue length publisher and auto scaling exist only in AWS.
