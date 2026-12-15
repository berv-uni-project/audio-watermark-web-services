mock_provider "aws" {
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_region" {
    defaults = { name = "eu-west-1" }
  }
}

variables {
  environment         = "dev"
  project             = "awws"
  owner               = "platform"
  bucket_arn          = "arn:aws:s3:::awws-dev"
  ecr_repository_arns = ["arn:aws:ecr:eu-west-1:123456789012:repository/awws-dev-api"]
}

run "exact_arns_and_prefixes_are_accepted" {
  command = plan
  variables {
    services = {
      api = {
        bucket_write_prefixes = ["uploads/"]
        secret_arns           = ["arn:aws:secretsmanager:eu-west-1:123456789012:secret:awws/dev/secret-key-AbCdEf"]
        log_group_name        = "/ecs/awws-dev-api"
      }
    }
  }
  assert {
    condition     = length(aws_iam_role.task) == 1 && length(aws_iam_role.execution) == 1
    error_message = "each service must get its own task and execution role"
  }
}

run "wildcard_secret_arn_is_rejected" {
  command = plan
  variables {
    services = {
      api = {
        secret_arns    = ["arn:aws:secretsmanager:eu-west-1:123456789012:secret:awws/*"]
        log_group_name = "/ecs/awws-dev-api"
      }
    }
  }
  expect_failures = [var.services]
}

run "bucket_wide_or_wildcard_prefix_is_rejected" {
  command = plan
  variables {
    services = {
      worker = {
        bucket_read_prefixes = ["*"]
        log_group_name       = "/ecs/awws-dev-worker"
      }
    }
  }
  expect_failures = [var.services]
}

