# Runbook: restore the database from backup

PostgreSQL holds only Job records and Reference_Mode links (`jobs`, `references`). Audio, results,
and reference images are in S3, and watermark keys are not stored. A restore therefore loses at most
Job history since the backup, and Jobs that were running at the time.

RDS keeps automated backups (7 days minimum, 14 days in `prod`) and takes a final snapshot when an
instance is deleted in `prod`. `prod` also has Multi-AZ and deletion protection. These are set in
`infra/envs/<env>/terraform.tfvars`.

## Decide what you need

| Situation | Action |
|---|---|
| A few rows were deleted or changed by mistake | Restore to a new instance at a point in time, copy the rows back, delete the new instance. |
| The database is damaged or the instance is lost | Restore to a new instance, then switch the Environment to it. |
| A bad migration | Try a [schema rollback](rollback.md) first. Restore only if data was lost. |

Never restore over the live instance. RDS restores always create a new instance.

## Steps

1. **Stop writers (when switching the Environment).** Scale the API and the Worker to zero so that no
   Job writes to a database that you are about to replace:

   ```bash
   aws ecs update-service --cluster awws-<env> --service awws-<env>-api --desired-count 0
   aws ecs update-service --cluster awws-<env> --service awws-<env>-worker --desired-count 0
   ```

   The Worker service is under auto scaling. Set the minimum capacity of its scalable target to 0
   for the duration (`aws application-autoscaling register-scalable-target ... --min-capacity 0`),
   or it scales back up. Record the old values to put them back.
2. **Pick the restore point.** Latest restorable time or a time just before the incident:

   ```bash
   aws rds describe-db-instance-automated-backups --db-instance-identifier awws-<env>-postgres \
     --query 'DBInstanceAutomatedBackups[].RestoreWindow'
   ```

3. **Restore to a new instance.** Reuse the settings of the original so that the security group,
   subnet group, and parameter group match:

   ```bash
   aws rds restore-db-instance-to-point-in-time \
     --source-db-instance-identifier awws-<env>-postgres \
     --target-db-instance-identifier awws-<env>-postgres-restored \
     --restore-time <UTC-timestamp> \
     --db-subnet-group-name awws-<env>-db \
     --vpc-security-group-ids <same-security-group-ids> \
     --no-publicly-accessible
   ```

   Use `--use-latest-restorable-time` instead of `--restore-time` for the newest state. To restore from
   a manual or final snapshot, use `aws rds restore-db-instance-from-db-snapshot` with the same network
   options. Wait for status `available`.
4. **Check the data.** Connect from inside the VPC (a one-off ECS task with the API image, or a
   bastion that your organisation provides) and check the row counts and the newest `created_at` in
   `jobs`. Do not open the database to the internet.
5. **Switch or copy.**
   - *Copy rows back:* export the rows you need from the restored instance and insert them into the live one. Then delete the restored instance.
   - *Switch the Environment:* the services read the database address and credentials from their environment (`DB_HOST`, and the master secret that RDS manages). The new instance has its own endpoint and master secret. Bring it under Terraform control, or point the stack at it, before the next apply, because Terraform otherwise tries to recreate the original. Import the restored instance into the state and remove the old one. Test this procedure in `dev` first, and keep the damaged instance until the switch is verified.
6. **Start the services again.** Restore the Worker auto scaling minimum, set the desired counts back
   (`api`: `desired_count` in `terraform.tfvars`, `worker`: `min_capacity`), and wait for the rollout.
7. **Check.** `/health/ready` is 200, a new Job finishes, an old Job id returns its record.

## After the restore

- Jobs that were `started` or `queued` at the time may be missing from the restored database. Their
  Redis queue entries now refer to unknown Jobs. The Worker logs "task for an unknown job ignored" and
  drops them. Users can submit those Jobs again.
- Reference_Mode links in the `references` table may be missing for images that were stored after the
  restore point. The stored images still exist in S3 under `references/<owner>/`, but the Reference_ID
  in already watermarked audio no longer resolves until its row is recreated. Compare the S3 keys with
  the table and recreate the rows if the data allows.
- Record the incident, and check that backup retention in `terraform.tfvars` still meets your needs.

## Practice

Do a restore into a throwaway instance in `staging` every quarter and write down how long it took. A
backup that was never restored is not a tested backup.
