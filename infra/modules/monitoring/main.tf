data "aws_caller_identity" "current" {}

locals {
  name       = "${var.project}-${var.environment}"
  account_id = data.aws_caller_identity.current.account_id
  tags = merge(var.extra_tags, {
    Environment = var.environment
    project     = var.project
    owner       = var.owner
  })
  t = var.thresholds

  # Namespace of the metrics the Worker log filters produce.
  job_namespace = "${var.project}/${var.environment}/Jobs"

  alarm_actions        = [aws_sns_topic.alarms.arn]
  restart_loop_periods = var.thresholds.restart_loop_minutes
  db_free_storage_threshold_bytes = (
    var.db_allocated_storage_gib * 1073741824 * var.thresholds.db_free_storage_percent / 100
  )
}

# ---- SNS notification (Req 15.3)

resource "aws_sns_topic" "alarms" {
  name              = "${local.name}-alarms"
  kms_master_key_id = var.sns_kms_key_arn
  tags              = merge(local.tags, { Name = "${local.name}-alarms" })
}

data "aws_iam_policy_document" "alarms_topic" {
  statement {
    sid       = "AllowCloudWatchAlarms"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.alarms.arn]
    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["sns:Publish", "sns:Subscribe"]
    resources = [aws_sns_topic.alarms.arn]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_sns_topic_policy" "alarms" {
  arn    = aws_sns_topic.alarms.arn
  policy = data.aws_iam_policy_document.alarms_topic.json
}

resource "aws_sns_topic_subscription" "email" {
  for_each = toset(var.notification_emails)

  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = each.value
}

# ---- Job counts from the Worker log group (created by the ecs_service module, only referenced here).
# The Worker writes one JSON line per event. "job finished" and "job failed" are the terminal events.

resource "aws_cloudwatch_log_metric_filter" "jobs_finished" {
  name           = "${local.name}-jobs-finished"
  log_group_name = var.worker_log_group_name
  pattern        = "{ $.message = \"job finished\" }"

  metric_transformation {
    name          = "JobsFinished"
    namespace     = local.job_namespace
    value         = "1"
    default_value = "0"
  }
}

resource "aws_cloudwatch_log_metric_filter" "jobs_failed" {
  name           = "${local.name}-jobs-failed"
  log_group_name = var.worker_log_group_name
  pattern        = "{ $.message = \"job failed\" }"

  metric_transformation {
    name          = "JobsFailed"
    namespace     = local.job_namespace
    value         = "1"
    default_value = "0"
  }
}

# ---- API 5xx rate

resource "aws_cloudwatch_metric_alarm" "api_5xx" {
  alarm_name          = "${local.name}-api-5xx-rate"
  alarm_description   = "API 5xx responses exceed ${local.t.api_5xx_rate_percent}% of requests."
  comparison_operator = "GreaterThanThreshold"
  threshold           = local.t.api_5xx_rate_percent
  evaluation_periods  = var.evaluation_periods
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  metric_query {
    id          = "rate"
    expression  = "IF(requests >= ${local.t.api_min_requests}, 100 * errors / requests, 0)"
    label       = "API 5xx rate (%)"
    return_data = true
  }
  metric_query {
    id = "errors"
    metric {
      namespace   = "AWS/ApplicationELB"
      metric_name = "HTTPCode_Target_5XX_Count"
      period      = var.period_seconds
      stat        = "Sum"
      dimensions = {
        LoadBalancer = var.alb_arn_suffix
        TargetGroup  = var.target_group_arn_suffix
      }
    }
  }
  metric_query {
    id = "requests"
    metric {
      namespace   = "AWS/ApplicationELB"
      metric_name = "RequestCount"
      period      = var.period_seconds
      stat        = "Sum"
      dimensions = {
        LoadBalancer = var.alb_arn_suffix
        TargetGroup  = var.target_group_arn_suffix
      }
    }
  }

  tags = merge(local.tags, { Name = "${local.name}-api-5xx-rate" })
}

# ---- Job failure rate

resource "aws_cloudwatch_metric_alarm" "job_failure_rate" {
  alarm_name          = "${local.name}-job-failure-rate"
  alarm_description   = "Failed Jobs exceed ${local.t.job_failure_rate_percent}% of finished and failed Jobs. Failures include Jobs that fail on bad user input."
  comparison_operator = "GreaterThanThreshold"
  threshold           = local.t.job_failure_rate_percent
  evaluation_periods  = var.evaluation_periods
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  metric_query {
    id          = "rate"
    expression  = "IF(failed + finished >= ${local.t.job_min_count}, 100 * failed / (failed + finished), 0)"
    label       = "Job failure rate (%)"
    return_data = true
  }
  metric_query {
    id = "failed"
    metric {
      namespace   = local.job_namespace
      metric_name = aws_cloudwatch_log_metric_filter.jobs_failed.metric_transformation[0].name
      period      = var.period_seconds
      stat        = "Sum"
    }
  }
  metric_query {
    id = "finished"
    metric {
      namespace   = local.job_namespace
      metric_name = aws_cloudwatch_log_metric_filter.jobs_finished.metric_transformation[0].name
      period      = var.period_seconds
      stat        = "Sum"
    }
  }

  tags = merge(local.tags, { Name = "${local.name}-job-failure-rate" })
}

# ---- Queue depth (metric written by the autoscaling module)

resource "aws_cloudwatch_metric_alarm" "queue_depth" {
  alarm_name          = "${local.name}-queue-depth"
  alarm_description   = "More than ${local.t.queue_depth} Jobs wait in the queue."
  namespace           = var.queue_metric.namespace
  metric_name         = var.queue_metric.metric_name
  dimensions          = var.queue_metric.dimensions
  statistic           = "Maximum"
  period              = var.period_seconds
  comparison_operator = "GreaterThanThreshold"
  threshold           = local.t.queue_depth
  evaluation_periods  = var.evaluation_periods
  # A missing metric means the publisher stopped, so the queue cannot be judged. Alarm on it.
  treat_missing_data = "breaching"
  alarm_actions      = local.alarm_actions
  ok_actions         = local.alarm_actions

  tags = merge(local.tags, { Name = "${local.name}-queue-depth" })
}

# ---- Database

resource "aws_cloudwatch_metric_alarm" "db_cpu" {
  alarm_name          = "${local.name}-db-cpu"
  alarm_description   = "Database CPU above ${local.t.db_cpu_percent}%."
  namespace           = "AWS/RDS"
  metric_name         = "CPUUtilization"
  dimensions          = { DBInstanceIdentifier = var.db_instance_identifier }
  statistic           = "Average"
  period              = var.period_seconds
  comparison_operator = "GreaterThanThreshold"
  threshold           = local.t.db_cpu_percent
  evaluation_periods  = var.evaluation_periods
  treat_missing_data  = "missing"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  tags = merge(local.tags, { Name = "${local.name}-db-cpu" })
}

resource "aws_cloudwatch_metric_alarm" "db_storage" {
  alarm_name          = "${local.name}-db-free-storage"
  alarm_description   = "Database free storage below ${local.t.db_free_storage_percent}% of ${var.db_allocated_storage_gib} GiB."
  namespace           = "AWS/RDS"
  metric_name         = "FreeStorageSpace"
  dimensions          = { DBInstanceIdentifier = var.db_instance_identifier }
  statistic           = "Minimum"
  period              = var.period_seconds
  comparison_operator = "LessThanThreshold"
  threshold           = local.db_free_storage_threshold_bytes
  evaluation_periods  = var.evaluation_periods
  treat_missing_data  = "missing"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  tags = merge(local.tags, { Name = "${local.name}-db-free-storage" })
}

# ---- Redis memory, one alarm per node

resource "aws_cloudwatch_metric_alarm" "redis_memory" {
  for_each = toset(var.redis_node_ids)

  alarm_name          = "${local.name}-redis-memory-${each.value}"
  alarm_description   = "Redis node ${each.value} memory above ${local.t.redis_memory_percent}%."
  namespace           = "AWS/ElastiCache"
  metric_name         = "DatabaseMemoryUsagePercentage"
  dimensions          = { CacheClusterId = each.value }
  statistic           = "Maximum"
  period              = var.period_seconds
  comparison_operator = "GreaterThanThreshold"
  threshold           = local.t.redis_memory_percent
  evaluation_periods  = var.evaluation_periods
  treat_missing_data  = "missing"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  tags = merge(local.tags, { Name = "${local.name}-redis-memory-${each.value}" })
}

# ---- Restart loops
# A task that crashes and is replaced keeps the service below its desired count. The alarm fires when
# running tasks stay under desired tasks for restart_loop_minutes in a row. Uses Container Insights.

resource "aws_cloudwatch_metric_alarm" "restart_loop" {
  for_each = var.ecs_service_names

  alarm_name          = "${local.name}-${each.key}-restart-loop"
  alarm_description   = "Service ${each.value} ran below its desired task count for ${local.t.restart_loop_minutes} minutes. Tasks are crashing or failing to start."
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  evaluation_periods  = local.restart_loop_periods
  datapoints_to_alarm = local.restart_loop_periods
  treat_missing_data  = "notBreaching"
  alarm_actions       = local.alarm_actions
  ok_actions          = local.alarm_actions

  metric_query {
    id          = "missing"
    expression  = "desired - running"
    label       = "Tasks below desired"
    return_data = true
  }
  metric_query {
    id = "desired"
    metric {
      namespace   = "ECS/ContainerInsights"
      metric_name = "DesiredTaskCount"
      period      = 60
      stat        = "Minimum"
      dimensions = {
        ClusterName = var.cluster_name
        ServiceName = each.value
      }
    }
  }
  metric_query {
    id = "running"
    metric {
      namespace   = "ECS/ContainerInsights"
      metric_name = "RunningTaskCount"
      period      = 60
      stat        = "Minimum"
      dimensions = {
        ClusterName = var.cluster_name
        ServiceName = each.value
      }
    }
  }

  tags = merge(local.tags, { Name = "${local.name}-${each.key}-restart-loop" })
}
