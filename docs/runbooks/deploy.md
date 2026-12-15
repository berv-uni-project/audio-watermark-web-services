# Runbook: deploy

Creates or updates one Environment. The Terraform code, the variable files, and the first-time
setup are described in [infra/README.md](../../infra/README.md).

## How a release reaches an Environment

1. A merge to `main` runs `publish-images.yml`. It pushes the `api` and `worker` images to ECR. The
   only tag is the full commit SHA, and the ECR repositories are immutable, so a tag never changes.
2. The same merge runs `infra.yml`. It deploys `dev` automatically. `staging` and `prod` wait for a
   manual approval by the required reviewers of the GitHub Environment.
3. Terraform updates the ECS task definitions with the image tag of the Environment
   (`image_tag` in `infra/envs/<env>/terraform.tfvars`). ECS then replaces the tasks with a rolling
   deployment (100 percent minimum healthy, 200 percent maximum) and rolls back by itself when the new
   tasks keep failing (deployment circuit breaker).

> **Check the image tag before you approve.** The committed `terraform.tfvars` files set
> `image_tag = "latest"`, but the publish workflow pushes only SHA tags and ECR forbids overwriting
> tags. Until the tag is set to a SHA that exists in ECR, the tasks cannot pull their image. Set
> `image_tag` to the SHA you want to ship, in a commit that goes through review. This is a gap in
> the current setup, not a feature.

## Before you start

- The change is merged, and the `summary` check on `main` is green.
- The SHA you ship exists in both ECR repositories: `aws ecr describe-images --repository-name awws/<env>/api --image-ids imageTag=<sha>` and the same for `awws/<env>/worker`.
- Alembic migrations in the release are backwards compatible with the running version (add columns
  and tables first, drop later), because old tasks keep serving while new ones start.
- **prod:** an on-call person is available, and the [rollback runbook](rollback.md) is open.

## Steps

### 1. Run the database migration (one-off, before the services)

The API and the Worker never migrate on start. A non-development Environment applies Alembic in a
separate one-off step. The Terraform code does not create a migration task, so run the API image
with another command, in the same subnets and security group as the API service:

```bash
CLUSTER=awws-<env>
TASK_DEF=$(aws ecs describe-services --cluster $CLUSTER --services awws-<env>-api \
  --query 'services[0].taskDefinition' --output text)
NETWORK=$(aws ecs describe-services --cluster $CLUSTER --services awws-<env>-api \
  --query 'services[0].networkConfiguration' --output json)

aws ecs run-task --cluster $CLUSTER --launch-type FARGATE --task-definition "$TASK_DEF" \
  --network-configuration "$NETWORK" \
  --overrides '{"containerOverrides":[{"name":"api","command":["alembic","upgrade","head"]}]}'
```

The task definition in use points at the *old* image, which does not contain the new migrations. To
migrate with the *new* image, register a copy of that task definition with the new image tag
(`aws ecs register-task-definition`) and pass the copy to `--task-definition`. Wait for the task to
stop and check that its exit code is 0:

```bash
aws ecs describe-tasks --cluster $CLUSTER --tasks <task-arn> \
  --query 'tasks[0].containers[0].exitCode'
```

Read the output in the log group `/ecs/awws-<env>-api`. A non-zero exit code means the schema is
unchanged or half changed. Stop and fix it before you deploy the services.

### 2. Apply Terraform

Automatic for `dev`. For `staging` and `prod`, approve the job in GitHub. By hand:

```bash
make deploy ENV=<env>          # runs terraform init, then apply, with infra/envs/<env>/terraform.tfvars
```

Needs AWS credentials, plus `AUTH0_CLIENT_ID` and `AUTH0_CLIENT_SECRET` of the machine-to-machine
client in your shell. Never write them to a file. `TERRAFORM=tofu` selects OpenTofu.

### 3. Check

- `aws ecs describe-services --cluster awws-<env> --services awws-<env>-api awws-<env>-worker --query 'services[].{name:serviceName,desired:desiredCount,running:runningCount,rollout:deployments[0].rolloutState}'` shows `COMPLETED` and `running` equal to `desired`.
- `curl -fsS https://<api-host>/health/ready` answers HTTP 200. Readiness checks the database, Redis, and the Object_Store.
- Submit a small embed Job and an extract Job from the mobile app or with the API. Both must reach `finished`.
- Watch the alarms for 15 minutes: `aws cloudwatch describe-alarms --alarm-name-prefix awws-<env>- --state-value ALARM`.

## First deployment of a new Environment

1. Complete the first-time setup of [infra/README.md](../../infra/README.md): state bucket, backend files, placeholders in `terraform.tfvars`, and for `staging` and `prod` a certificate ARN.
2. `make deploy ENV=<env>` creates the registries and the rest, but the services cannot start yet, because the registries are empty.
3. Push the `api` and `worker` images to the URLs in the `ecr_repository_urls` output, with the tag of `image_tag`.
4. Run the migration (step 1), then `make deploy ENV=<env>` again.

## If it fails

- Terraform fails on a validation or precondition (for example Redis without Multi-AZ in `prod`): the message names the variable. Fix the variable file. Nothing was changed.
- Tasks do not start or restart in a loop: the `restart-loop` alarm fires after 5 minutes. Read the stopped-task reason (`aws ecs describe-tasks`) and the log group. A missing image tag and a missing secret are the usual causes.
- The migration failed: see step 1. Do not deploy the services on a failed migration.
- Otherwise follow the [rollback runbook](rollback.md).
