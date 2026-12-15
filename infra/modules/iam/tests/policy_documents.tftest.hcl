# Least-privilege checks on the rendered policy JSON (Requirements 10.7, 18.24).
# The mock provider returns a fixed string for aws_iam_policy_document, so this file uses the
# real aws provider with offline settings. aws_iam_policy_document is evaluated locally by the
# provider and needs no AWS call. The two account lookups are overridden. Nothing is created.
provider "aws" {
  region                      = "eu-west-1"
  access_key                  = "test"
  secret_key                  = "test"
  skip_credentials_validation = true
  skip_requesting_account_id  = true
  skip_metadata_api_check     = true
  skip_region_validation      = true
}

override_data {
  target = data.aws_caller_identity.current
  values = { account_id = "123456789012" }
}

override_data {
  target = data.aws_region.current
  values = { name = "eu-west-1" }
}

variables {
  environment                 = "prod"
  project                     = "awws"
  owner                       = "platform"
  bucket_arn                  = "arn:aws:s3:::awws-prod"
  redis_replication_group_arn = "arn:aws:elasticache:eu-west-1:123456789012:replicationgroup:awws-prod"
  ecr_repository_arns         = ["arn:aws:ecr:eu-west-1:123456789012:repository/awws/prod/api"]
  services = {
    api = {
      bucket_read_prefixes   = ["results/"]
      bucket_write_prefixes  = ["uploads/"]
      bucket_delete_prefixes = []
      secret_arns            = ["arn:aws:secretsmanager:eu-west-1:123456789012:secret:awws/prod/secret-key-AbCdEf"]
      redis_access           = true
      log_group_name         = "/ecs/awws-prod-api"
    }
    worker = {
      bucket_read_prefixes   = ["uploads/"]
      bucket_write_prefixes  = ["results/"]
      bucket_delete_prefixes = ["uploads/"]
      secret_arns            = []
      redis_access           = true
      log_group_name         = "/ecs/awws-prod-worker"
    }
  }
}

run "task_policies_grant_only_own_prefixes" {
  command = plan

  # No Allow statement may use a wildcard action or an unscoped S3 resource.
  assert {
    condition = alltrue(flatten([
      for k, d in data.aws_iam_policy_document.task : [
        for s in flatten([jsondecode(d.json).Statement]) :
        !contains(flatten([s.Action]), "*") && !contains(flatten([s.Resource]), "*")
      ]
    ]))
    error_message = "task policies must not use Action '*' or Resource '*'"
  }

  assert {
    condition = alltrue(flatten([
      for k, d in data.aws_iam_policy_document.task : [
        for s in flatten([jsondecode(d.json).Statement]) :
        !strcontains(join(",", flatten([s.Action])), "s3:*")
      ]
    ]))
    error_message = "task policies must not allow s3:*"
  }

  # api may read results/ only and write uploads/ only, never delete.
  assert {
    condition = (
      contains(flatten([for s in flatten([jsondecode(data.aws_iam_policy_document.task["api"].json).Statement]) : s.Resource if s.Sid == "ReadOwnPrefix"]), "arn:aws:s3:::awws-prod/results/*")
      && contains(flatten([for s in flatten([jsondecode(data.aws_iam_policy_document.task["api"].json).Statement]) : s.Resource if s.Sid == "WriteOwnPrefix"]), "arn:aws:s3:::awws-prod/uploads/*")
      && length([for s in flatten([jsondecode(data.aws_iam_policy_document.task["api"].json).Statement]) : s if s.Sid == "DeleteOwnPrefix"]) == 0
    )
    error_message = "api must read results/, write uploads/ and not delete"
  }

  # worker may delete only the uploads/ prefix.
  assert {
    condition = flatten([
      for s in flatten([jsondecode(data.aws_iam_policy_document.task["worker"].json).Statement]) : s.Resource if s.Sid == "DeleteOwnPrefix"
    ]) == ["arn:aws:s3:::awws-prod/uploads/*"]
    error_message = "worker may delete only uploads/"
  }

  # ListBucket is limited by the s3:prefix condition.
  assert {
    condition = alltrue([
      for k, d in data.aws_iam_policy_document.task : alltrue([
        for s in flatten([jsondecode(d.json).Statement]) :
        s.Sid != "ListOwnPrefix" || strcontains(jsonencode(s.Condition), "s3:prefix")
      ])
    ])
    error_message = "ListBucket must carry an s3:prefix condition"
  }

  # Redis access names the one replication group.
  assert {
    condition = flatten([
      for s in flatten([jsondecode(data.aws_iam_policy_document.task["api"].json).Statement]) : s.Resource if s.Sid == "OwnRedis"
    ]) == [var.redis_replication_group_arn]
    error_message = "elasticache:Connect must target only this Environment's replication group"
  }
}

run "final_task_policy_denies_everything_outside_the_prefixes" {
  command = plan

  assert {
    condition = alltrue([
      for k, d in data.aws_iam_policy_document.task_final : anytrue([
        for s in flatten([jsondecode(d.json).Statement]) :
        s.Sid == "DenyOutsideBucketPrefixes" && s.Effect == "Deny" && contains(flatten([s.NotResource]), var.bucket_arn)
      ])
    ])
    error_message = "each task policy must deny S3 access outside its prefixes"
  }

  assert {
    condition = !contains(
      flatten([for s in flatten([jsondecode(data.aws_iam_policy_document.task_final["api"].json).Statement]) : try(s.NotResource, [])]),
      "arn:aws:s3:::awws-prod/*",
    )
    error_message = "the deny exception list must not cover the whole bucket"
  }
}

run "execution_policy_is_scoped_to_own_logs_secrets_and_images" {
  command = plan

  assert {
    condition = alltrue(flatten([
      for k, d in data.aws_iam_policy_document.execution : [
        for s in flatten([jsondecode(d.json).Statement]) :
        s.Sid == "EcrAuth" || !contains(flatten([s.Resource]), "*")
      ]
    ]))
    error_message = "only ecr:GetAuthorizationToken may use Resource '*'"
  }

  assert {
    condition = toset(flatten([
      for s in flatten([jsondecode(data.aws_iam_policy_document.execution["api"].json).Statement]) : s.Resource if s.Sid == "OwnSecrets"
    ])) == toset(var.services["api"].secret_arns)
    error_message = "api may read exactly its own secrets"
  }

  assert {
    condition = length([
      for s in flatten([jsondecode(data.aws_iam_policy_document.execution["worker"].json).Statement]) : s if s.Sid == "OwnSecrets"
    ]) == 0
    error_message = "a service without secrets gets no secret permission"
  }

  assert {
    condition = alltrue([
      for s in flatten([jsondecode(data.aws_iam_policy_document.execution["api"].json).Statement]) :
      !contains(flatten([s.Action]), "secretsmanager:*") && !contains(flatten([s.Action]), "ecr:*")
    ])
    error_message = "execution policy must not use service wildcards"
  }
}

run "roles_are_assumable_only_by_ecs_tasks_of_this_account" {
  command = plan

  assert {
    condition = (
      strcontains(data.aws_iam_policy_document.assume.json, "ecs-tasks.amazonaws.com")
      && strcontains(data.aws_iam_policy_document.assume.json, "123456789012")
    )
    error_message = "trust policy must name ecs-tasks and condition on the account"
  }
}
