# ADR-0002: Terraform as IaC tool, OpenTofu compatible (Decision B)

Status: Accepted

## Context

The whole AWS environment must be reproducible with one command to create it and one to destroy
it (Requirement 10.3, 10.4).

## Decision

Define infrastructure in Terraform, in reusable modules under `infra/modules/` and a root module in
`infra/stack/`. Each Environment has its own `terraform.tfvars` and `backend.hcl` in
`infra/envs/<env>/`. State lives in an encrypted S3 bucket with state locking. The code uses no
feature that OpenTofu lacks, so `TERRAFORM=tofu make deploy ENV=dev` works.

An earlier draft recommended OpenTofu. Terraform was chosen because the team already knows it;
OpenTofu stays a drop-in replacement (Requirement 10.16).

## Alternatives considered

- Pulumi: general-purpose languages, but adds a runtime and a state service to learn.
- AWS CDK: AWS-only and generates CloudFormation, which gives slower feedback and harder reviews of
  diffs.

## Consequences

- `make infra-test` runs `fmt -check`, `validate`, and `terraform test` for every module without AWS
  credentials.
- Retention deletion and IAM least privilege are verified through IaC checks, not local tests,
  because the local emulator cannot enforce them (Requirement 18.24).
- Terraform provider and module versions are kept current by Dependabot.

Related requirements: 10, 13, 14.
