# Infrastructure

Terraform (OpenTofu compatible, `>= 1.10`) for the AWS environments `dev`, `staging` and `prod`.

| Path | Purpose |
| --- | --- |
| `modules/` | Reusable modules: network, ecr, s3, rds, elasticache, secrets, iam, alb, ecs_service, autoscaling, monitoring, auth0. |
| `stack/` | The root module. It wires every module. It has no Environment-specific value. |
| `envs/<env>/terraform.tfvars` | All values of one Environment (name, region, sizes, domain). |
| `envs/<env>/backend.hcl` | S3 backend settings of one Environment: encrypted, state locking with `use_lockfile`. |
| `bootstrap/` | One-time creation of the state bucket. |

## First-time setup

1. Create the state bucket once, with local state:
   `terraform -chdir=infra/bootstrap init && terraform -chdir=infra/bootstrap apply -var region=us-east-1 -var state_bucket_name=<unique-name> -var project=awws -var owner=<team>`
2. Put the bucket name in `infra/envs/*/backend.hcl`.
3. Replace the placeholders in `infra/envs/<env>/terraform.tfvars` (`auth0_domain`, domains and callback URLs). Staging and prod also need `certificate_arn` (set it in the file or export `TF_VAR_certificate_arn`).
4. Export AWS credentials and the Auth0 management credentials in your shell:
   `AUTH0_CLIENT_ID` and `AUTH0_CLIENT_SECRET` belong to a machine-to-machine application with Management API access. Never write them to a file.

## Deploy and destroy

```
make deploy ENV=dev
make destroy ENV=dev
```

`deploy` runs `terraform init` against the Environment backend and then `apply` with its variable file. Pass `TF_APPLY_ARGS=-auto-approve` for CI.
`destroy` removes every resource of `dev` and `staging`.

The first deploy of the services needs images in ECR. Apply once, push the `api` and `worker` images to the URLs in the `ecr_repository_urls` output with the tag from `image_tag`, then apply again.

## Protected resources in prod

- RDS: deletion protection, at least 7 days of backups, a final snapshot, encryption at rest.
- Load balancer: deletion protection.
- Bucket, ECR repositories, secrets: never force-deleted (`s3_force_destroy`, `ecr_force_delete` false, 30 day secret recovery window).
- Redis: Multi-AZ with automatic failover and daily RDB snapshots (ElastiCache for Redis has no append-only file option).
- `terraform_data.prod_protection` carries `prevent_destroy`, so a plain `terraform destroy` of prod is refused before it changes anything.

`make destroy ENV=prod` removes only the compute of prod: the API and Worker services, auto scaling and the alarms. The network, data stores, secrets, IAM and Auth0 stay.

## State and secrets

The state holds generated secret values (the application `secret-key`). Keep the backend encrypted and restrict access to the bucket. No secret is written to outputs or to these files.
