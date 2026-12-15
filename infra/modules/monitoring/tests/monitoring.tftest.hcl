mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = { account_id = "123456789012" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
}

variables {
  environment              = "dev"
  project                  = "awws"
  owner                    = "platform"
  worker_log_group_name    = "/ecs/awws-dev-worker"
  alb_arn_suffix           = "app/awws-dev/abc123"
  target_group_arn_suffix  = "targetgroup/awws-dev-api/def456"
  cluster_name             = "awws-dev"
  ecs_service_names        = { api = "awws-dev-api", worker = "awws-dev-worker" }
  db_instance_identifier   = "awws-dev"
  db_allocated_storage_gib = 20
  redis_node_ids           = ["awws-dev-redis-001", "awws-dev-redis-002"]
  queue_metric = {
    namespace   = "awws/dev/Queue"
    metric_name = "QueueLength"
    dimensions  = { Queue = "default" }
  }
}

run "every_alarm_notifies_the_topic" {
  command = plan
  assert {
    condition     = length(output.alarm_names) == 5 + 2 + 2
    error_message = "expected 5 fixed alarms, 2 Redis node alarms and 2 restart-loop alarms"
  }
  assert {
    condition = alltrue([
      length(aws_cloudwatch_metric_alarm.api_5xx.alarm_actions) == 1,
      length(aws_cloudwatch_metric_alarm.db_storage.alarm_actions) == 1,
      length(aws_cloudwatch_metric_alarm.queue_depth.alarm_actions) == 1,
    ])
    error_message = "alarms must notify the SNS topic"
  }
}

run "db_storage_threshold_is_a_percentage_of_allocated_storage" {
  command = plan
  assert {
    condition     = aws_cloudwatch_metric_alarm.db_storage.threshold == 20 * 1073741824 * 20 / 100
    error_message = "20% of 20 GiB expected"
  }
}

run "invalid_threshold_is_rejected" {
  command = plan
  variables {
    thresholds = { db_cpu_percent = 150 }
  }
  expect_failures = [var.thresholds]
}
