mock_provider "aws" {
  mock_data "aws_region" {
    defaults = { name = "eu-west-1" }
  }
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
}

variables {
  environment        = "dev"
  project            = "awws"
  owner              = "platform"
  cluster_name       = "awws-dev"
  service_name       = "awws-dev-worker"
  redis_host         = "master.awws-dev-redis.abc123.euw1.cache.amazonaws.com"
  subnet_ids         = ["subnet-aaaa1111", "subnet-bbbb2222"]
  security_group_ids = ["sg-aaaa1111"]
}

run "configurable_min_and_max_reach_the_scalable_target" {
  command = plan
  variables {
    min_capacity = 2
    max_capacity = 10
  }
  assert {
    condition     = aws_appautoscaling_target.worker.min_capacity == 2 && aws_appautoscaling_target.worker.max_capacity == 10
    error_message = "min and max must come from the variables"
  }
  assert {
    condition     = aws_appautoscaling_target.worker.resource_id == "service/awws-dev/awws-dev-worker"
    error_message = "resource_id must address the Worker service"
  }
}

run "queue_metric_output_matches_the_namespace_used_for_scaling" {
  command = plan
  assert {
    condition     = output.queue_metric.namespace == "awws/dev/Queue" && output.queue_metric.dimensions.Queue == "default"
    error_message = "queue_metric must describe the published metric"
  }
}

run "max_below_min_is_rejected" {
  command = plan
  variables {
    min_capacity = 3
    max_capacity = 2
  }
  expect_failures = [aws_appautoscaling_target.worker]
}

run "zero_min_capacity_is_rejected" {
  command = plan
  variables {
    min_capacity = 0
  }
  expect_failures = [var.min_capacity]
}
