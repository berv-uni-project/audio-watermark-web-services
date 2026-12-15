# Runbook: roll back

Returns an Environment to the previous working version. There are two layers: the application
(images) and the schema (Alembic). Decide which one broke.

## Automatic rollback

ECS has the deployment circuit breaker enabled with rollback. When new tasks keep failing to start
or to pass health checks, ECS stops the rollout and returns to the last completed deployment. Check
`aws ecs describe-services --cluster awws-<env> --services awws-<env>-api --query 'services[0].deployments'`.
A `FAILED` rollout state with the old task definition running means the breaker already worked. In
that case fix the cause and deploy again. A new version that starts fine but misbehaves is not caught
by the breaker, so you roll back by hand.

## Roll back the application

1. Find the last good image tag. Use the commit SHA of the previous deployment: the previous
   successful `infra.yml` run for the Environment on the Actions page, or `git log -- infra/envs/<env>/terraform.tfvars`.
2. Check that the tag still exists: `aws ecr describe-images --repository-name awws/<env>/api --image-ids imageTag=<good-sha>`, and the same for `worker`. ECR keeps at most `ecr_max_image_count` images (10 in `dev`, 30 in `prod`), so a very old tag can be gone.
3. Set `image_tag = "<good-sha>"` in `infra/envs/<env>/terraform.tfvars` and deploy, either through a revert pull request (preferred for `staging` and `prod`, because it keeps the history and the approval) or by hand with `make deploy ENV=<env>`.
4. Check as in step 3 of the [deploy runbook](deploy.md): rollout `COMPLETED`, `/health/ready` is 200, a test embed and extract Job both finish.

For an emergency in `prod` that cannot wait for a pull request, point the service at the previous
task definition revision directly, then reconcile Terraform afterwards:

```bash
aws ecs update-service --cluster awws-prod --service awws-prod-api \
  --task-definition awws-prod-api:<previous-revision>
```

Terraform will want to undo this on its next apply. Open the revert pull request in the same hour so
that the next apply does not redeploy the bad version.

## Roll back the schema

Prefer not to. Migrations should be backwards compatible (add first, drop later), which lets the
previous application version run on the new schema. If the previous version cannot run on it:

1. Stop new work: scale the API to zero (`aws ecs update-service ... --desired-count 0`) or accept the failures for a short time. Jobs already in the queue continue.
2. Run the downgrade as a one-off task, as in step 1 of the [deploy runbook](deploy.md), with the command `alembic downgrade -1` and the image that contains the migration to undo.
3. Deploy the previous image.

A downgrade that drops a column or table loses its data. If the migration was destructive, restore
from a backup instead: [restore the database](restore-database.md).

## What happens to Jobs during a rollback

- A Job in `queued` stays in the Redis queue and is processed by the older Worker. A Job in `started`
  is returned to the queue when its task stops, because tasks are acknowledged late. The Worker
  claims a Job with a compare-and-set, so a repeated delivery does not produce a second result.
- The Watermark_Key for a queued Job lives in a Redis entry with a time limit (`KEY_ENTRY_TTL_SECONDS`,
  one hour by default). A Job that waits longer than that fails with `key_unavailable`, and the user
  submits it again.

## After the rollback

Record what happened, open an issue for the cause, and keep the bad SHA out of `image_tag` until it is fixed.
