data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  name         = "${var.project}-${var.environment}"
  function     = "${local.name}-queue-length-publisher"
  account_id   = data.aws_caller_identity.current.account_id
  region       = data.aws_region.current.name
  namespace    = coalesce(var.metric_namespace, "${var.project}/${var.environment}/Queue")
  queue_dim    = { Queue = var.queue_name }
  resource_id  = "service/${var.cluster_name}/${var.service_name}"
  insights_dim = { ClusterName = var.cluster_name, ServiceName = var.service_name }
  tags = merge(var.extra_tags, {
    Environment = var.environment
    project     = var.project
    owner       = var.owner
  })
}

# ---- Queue length publisher (Req 10.13). Redis lists have no native autoscaling signal.

data "archive_file" "publisher" {
  type        = "zip"
  source_file = "${path.module}/lambda/publisher.py"
  output_path = "${path.module}/.build/publisher.zip"
}

resource "aws_cloudwatch_log_group" "publisher" {
  name              = "/aws/lambda/${local.function}"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.log_kms_key_arn
  tags              = merge(local.tags, { Name = "/aws/lambda/${local.function}" })
}

data "aws_iam_policy_document" "publisher_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

data "aws_iam_policy_document" "publisher" {
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.publisher.arn}:*"]
  }
  statement {
    sid       = "PutQueueMetric"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"] # The action does not support resource-level scoping. The namespace condition limits it.
    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = [local.namespace]
    }
  }
  statement {
    sid = "VpcNetworkInterfaces"
    actions = [
      "ec2:CreateNetworkInterface",
      "ec2:DescribeNetworkInterfaces",
      "ec2:DeleteNetworkInterface",
    ]
    resources = ["*"] # Lambda VPC access needs these without resource-level scoping.
  }
}

resource "aws_iam_role" "publisher" {
  name               = local.function
  assume_role_policy = data.aws_iam_policy_document.publisher_assume.json
  tags               = merge(local.tags, { Name = local.function })
}

resource "aws_iam_role_policy" "publisher" {
  name   = "publish-queue-length"
  role   = aws_iam_role.publisher.id
  policy = data.aws_iam_policy_document.publisher.json
}

resource "aws_lambda_function" "publisher" {
  function_name    = local.function
  description      = "Writes the length of Redis list ${var.queue_name} to CloudWatch."
  role             = aws_iam_role.publisher.arn
  runtime          = "python3.12"
  handler          = "publisher.handler"
  filename         = data.archive_file.publisher.output_path
  source_code_hash = data.archive_file.publisher.output_base64sha256
  timeout          = 15
  memory_size      = 128
  architectures    = ["arm64"]

  # Overlapping runs would write the same value twice. One at a time is enough.
  reserved_concurrent_executions = 1

  environment {
    variables = {
      REDIS_HOST       = var.redis_host
      REDIS_PORT       = tostring(var.redis_port)
      REDIS_TLS        = var.redis_tls ? "true" : "false"
      QUEUE_NAME       = var.queue_name
      METRIC_NAMESPACE = local.namespace
      METRIC_NAME      = var.metric_name
    }
  }

  vpc_config {
    subnet_ids         = var.subnet_ids
    security_group_ids = var.security_group_ids
  }

  tracing_config {
    mode = "PassThrough"
  }

  depends_on = [aws_iam_role_policy.publisher, aws_cloudwatch_log_group.publisher]

  tags = merge(local.tags, { Name = local.function })
}

resource "aws_cloudwatch_event_rule" "publisher" {
  name                = "${local.function}-schedule"
  description         = "Runs the queue length publisher every minute."
  schedule_expression = "rate(1 minute)"
  tags                = merge(local.tags, { Name = "${local.function}-schedule" })
}

resource "aws_cloudwatch_event_target" "publisher" {
  rule = aws_cloudwatch_event_rule.publisher.name
  arn  = aws_lambda_function.publisher.arn
}

resource "aws_lambda_permission" "publisher" {
  statement_id  = "AllowEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.publisher.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.publisher.arn
}

# ---- Application Auto Scaling, target tracking on queue length per running task (Req 10.13)

resource "aws_appautoscaling_target" "worker" {
  service_namespace  = "ecs"
  resource_id        = local.resource_id
  scalable_dimension = "ecs:service:DesiredCount"
  min_capacity       = var.min_capacity
  max_capacity       = var.max_capacity

  lifecycle {
    precondition {
      condition     = var.max_capacity >= var.min_capacity
      error_message = "max_capacity must be greater than or equal to min_capacity."
    }
  }

  tags = merge(local.tags, { Name = "${local.name}-${var.service_name}-scaling" })
}

resource "aws_appautoscaling_policy" "queue_depth" {
  name               = "${local.name}-${var.service_name}-queue-depth"
  policy_type        = "TargetTrackingScaling"
  service_namespace  = aws_appautoscaling_target.worker.service_namespace
  resource_id        = aws_appautoscaling_target.worker.resource_id
  scalable_dimension = aws_appautoscaling_target.worker.scalable_dimension

  target_tracking_scaling_policy_configuration {
    target_value       = var.target_queue_length_per_task
    scale_out_cooldown = var.scale_out_cooldown_seconds
    scale_in_cooldown  = var.scale_in_cooldown_seconds

    customized_metric_specification {
      # Queue length divided by running tasks. With no running task the whole queue counts as backlog.
      metrics {
        id          = "backlog"
        label       = "Queued Jobs per running task"
        expression  = "IF(running > 0, queue / running, queue)"
        return_data = true
      }
      metrics {
        id          = "queue"
        return_data = false
        metric_stat {
          stat = "Maximum"
          metric {
            namespace   = local.namespace
            metric_name = var.metric_name
            dynamic "dimensions" {
              for_each = local.queue_dim
              content {
                name  = dimensions.key
                value = dimensions.value
              }
            }
          }
        }
      }
      # Needs Container Insights on the cluster (the ecs_service module container_insights variable).
      metrics {
        id          = "running"
        return_data = false
        metric_stat {
          stat = "Average"
          metric {
            namespace   = "ECS/ContainerInsights"
            metric_name = "RunningTaskCount"
            dynamic "dimensions" {
              for_each = local.insights_dim
              content {
                name  = dimensions.key
                value = dimensions.value
              }
            }
          }
        }
      }
    }
  }
}
