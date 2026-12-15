# Plan-level checks of the wiring with mocked providers (no AWS access needed).
mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = {
      names = ["us-east-1a", "us-east-1b", "us-east-1c"]
    }
  }
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }
  mock_data "aws_region" {
    defaults = {
      name = "us-east-1"
    }
  }
  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}"
    }
  }
}

mock_provider "auth0" {}
mock_provider "random" {}
mock_provider "archive" {}

variables {
  project                      = "awws"
  environment                  = "prod"
  owner                        = "platform-team"
  region                       = "us-east-1"
  vpc_cidr                     = "10.30.0.0/16"
  az_count                     = 2
  single_nat_gateway           = false
  alb_ingress_cidrs            = ["0.0.0.0/0"]
  app_port                     = 8000
  certificate_arn              = "arn:aws:acm:us-east-1:123456789012:certificate/00000000-0000-0000-0000-000000000000"
  allowed_hosts                = ["api.example.com"]
  alb_deletion_protection      = true
  image_tag                    = "test"
  ecr_max_image_count          = 30
  ecr_force_delete             = false
  s3_lifecycle_days            = 30
  s3_force_destroy             = false
  secrets_recovery_window_days = 30
  database = {
    engine_version         = "17"
    parameter_group_family = "postgres17"
    instance_class         = "db.t4g.medium"
    allocated_storage      = 50
    max_allocated_storage  = 200
    db_name                = "watermark"
    master_username        = "watermark"
    multi_az               = true
    backup_retention_days  = 14
    deletion_protection    = true
    skip_final_snapshot    = false
  }
  redis = {
    node_type                  = "cache.t4g.small"
    engine_version             = "7.1"
    parameter_group_name       = "default.redis7"
    num_cache_clusters         = 2
    multi_az_enabled           = true
    automatic_failover_enabled = true
    snapshot_retention_limit   = 7
    snapshot_window            = "02:00-03:00"
    maintenance_window         = "sun:05:00-sun:06:00"
  }
  api = {
    cpu           = 512
    memory        = 1024
    desired_count = 2
  }
  worker = {
    cpu                          = 2048
    memory                       = 4096
    ephemeral_storage_gib        = 30
    min_capacity                 = 2
    max_capacity                 = 10
    target_queue_length_per_task = 5
  }
  log_retention_days   = 90
  notification_emails  = []
  auth0_domain         = "tenant.us.auth0.com"
  auth0_api_audience   = "https://api.example.com"
  mobile_callback_urls = ["com.example.awws://callback"]
}

run "prod_is_protected" {
  command = plan

  assert {
    condition     = length(terraform_data.prod_protection) == 1
    error_message = "prod must carry the prevent_destroy guard."
  }
}

run "dev_has_no_guard" {
  command = plan

  variables {
    environment                  = "dev"
    certificate_arn              = null
    alb_deletion_protection      = false
    secrets_recovery_window_days = 0
    database = {
      engine_version         = "17"
      parameter_group_family = "postgres17"
      instance_class         = "db.t4g.micro"
      allocated_storage      = 20
      max_allocated_storage  = 50
      db_name                = "watermark"
      master_username        = "watermark"
      multi_az               = false
      backup_retention_days  = 1
      deletion_protection    = false
      skip_final_snapshot    = true
    }
    redis = {
      node_type                  = "cache.t4g.micro"
      engine_version             = "7.1"
      parameter_group_name       = "default.redis7"
      num_cache_clusters         = 1
      multi_az_enabled           = false
      automatic_failover_enabled = false
      snapshot_retention_limit   = 0
      snapshot_window            = "02:00-03:00"
      maintenance_window         = "sun:05:00-sun:06:00"
    }
  }

  assert {
    condition     = length(terraform_data.prod_protection) == 0
    error_message = "dev must be destroyable."
  }
}
