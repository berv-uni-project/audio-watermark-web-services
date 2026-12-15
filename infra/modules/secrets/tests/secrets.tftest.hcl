mock_provider "aws" {}
mock_provider "random" {}

variables {
  project           = "awws"
  owner             = "platform"
  generated_secrets = ["secret-key"]
  external_secrets  = ["auth0-client-secret"]
}

run "creates_one_secret_per_name_and_exports_only_arns" {
  command = plan
  variables {
    environment = "dev"
  }
  assert {
    condition     = length(aws_secretsmanager_secret.this) == 2
    error_message = "expected two secrets"
  }
  assert {
    condition     = length(aws_secretsmanager_secret_version.generated) == 1
    error_message = "only generated secrets get a version"
  }
}

run "prod_requires_recovery_window" {
  command = plan
  variables {
    environment          = "prod"
    recovery_window_days = 0
  }
  expect_failures = [aws_secretsmanager_secret.this]
}
