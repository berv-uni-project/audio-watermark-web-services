mock_provider "aws" {
  mock_data "aws_region" {
    defaults = { name = "eu-west-1" }
  }
}

variables {
  environment        = "dev"
  project            = "awws"
  owner              = "platform"
  service_name       = "worker"
  image              = "123456789012.dkr.ecr.eu-west-1.amazonaws.com/awws-dev-worker:abc123"
  cpu                = 1024
  memory             = 2048
  subnet_ids         = ["subnet-aaaa1111", "subnet-bbbb2222"]
  security_group_ids = ["sg-aaaa1111"]
  execution_role_arn = "arn:aws:iam::123456789012:role/awws-dev-worker-exec"
  task_role_arn      = "arn:aws:iam::123456789012:role/awws-dev-worker-task"
}

run "secrets_are_injected_as_ecs_secrets_not_environment" {
  command = plan
  variables {
    environment_variables = { LOG_LEVEL = "INFO" }
    secret_variables      = { SECRET_KEY = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:awws/dev/secret-key-AbCdEf" }
  }
  assert {
    condition     = length(local.container.secrets) == 1 && local.container.secrets[0].name == "SECRET_KEY"
    error_message = "SECRET_KEY must be an ECS secret"
  }
  assert {
    condition     = alltrue([for e in local.container.environment : e.name != "SECRET_KEY"])
    error_message = "SECRET_KEY must not be a plain environment variable"
  }
  assert {
    condition     = aws_ecs_service.this.network_configuration[0].assign_public_ip == false
    error_message = "tasks must not get public IPs"
  }
}

run "secret_like_environment_key_is_rejected" {
  command = plan
  variables {
    environment_variables = { DB_PASSWORD = "hunter2" }
  }
  expect_failures = [var.environment_variables]
}
