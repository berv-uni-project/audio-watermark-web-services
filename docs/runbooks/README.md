# Runbooks

Step-by-step procedures for operating the Platform on AWS. Each runbook lists what must be true
before you start, the steps, how to check the result, and what to do if it goes wrong.

| Runbook | Use it when |
|---|---|
| [Deploy](deploy.md) | You ship a new version or create an Environment. |
| [Roll back](rollback.md) | A deployment broke the API or the Worker. |
| [Rotate secrets](rotate-secrets.md) | A secret leaked, or on a schedule. |
| [Restore the database](restore-database.md) | Data was lost or corrupted. |
| [Scale the Worker](scale-worker.md) | The queue grows faster than the Worker drains it, or you want to cap cost. |
| [Diagnose a failed Job](diagnose-failed-job.md) | A user reports a Job in `failed`, or the job failure alarm fires. |

## Conventions

- `<env>` is `dev`, `staging`, or `prod`. Resource names follow `awws-<env>` (project `awws`). The
  names below match the Terraform modules in [infra](../../infra/README.md). If you set another
  `project` in `terraform.tfvars`, use that value instead of `awws`.
- Commands use the AWS CLI v2 and assume that you already signed in to the right AWS account with
  short-lived credentials. Check with `aws sts get-caller-identity` before every change.
- Replace every `<placeholder>`. No runbook needs a password or a key written into a command. Where a
  secret is needed, the runbook says to read it from Secrets Manager into an environment variable
  and not to paste it into a file or a ticket.
- Run the steps against `dev` or `staging` first when you can. `prod` has protection that changes
  some steps. The prod notes are marked **prod**.

## Names and places to look

| Thing | Name |
|---|---|
| ECS cluster | `awws-<env>` |
| ECS services | `awws-<env>-api`, `awws-<env>-worker` |
| CloudWatch log groups | `/ecs/awws-<env>-api`, `/ecs/awws-<env>-worker` |
| RDS instance | `awws-<env>-postgres` |
| Application secret | `awws/<env>/secret-key` in Secrets Manager |
| Database master secret | Generated and rotated by RDS in Secrets Manager. The ARN is the `master_user_secret_arn` output of the RDS module. |
| Alarm topic | SNS topic `awws-<env>-alarms` |
| Alarms | `awws-<env>-api-5xx-rate`, `-job-failure-rate`, `-queue-depth`, `-db-cpu`, `-db-free-storage`, `-redis-memory-<node>`, `-api-restart-loop`, `-worker-restart-loop` |
| Queue length metric | Namespace `awws/<env>/Queue`, metric `QueueLength`, dimension `Queue=default` |
| Job outcome metrics | Namespace `awws/<env>/Jobs`, metrics `JobsFinished`, `JobsFailed` |

The monitoring module defines the alarms and their default thresholds
(`infra/modules/monitoring/variables.tf`). Alarm notifications go to the e-mail addresses in
`notification_emails` of the Environment's `terraform.tfvars`.

See also: [architecture](../architecture.md) for the components, and the
[ADR index](../adr/README.md) for why they were chosen.
