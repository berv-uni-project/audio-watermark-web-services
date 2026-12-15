output "queue_metric" {
  description = "Queue length metric (namespace, metric_name, dimensions). Pass it to the monitoring module's queue_metric."
  value = {
    namespace   = local.namespace
    metric_name = var.metric_name
    dimensions  = local.queue_dim
  }
}

output "publisher_function_name" {
  description = "Name of the Lambda function that publishes the queue length."
  value       = aws_lambda_function.publisher.function_name
}

output "publisher_log_group_name" {
  description = "Log group of the queue length publisher."
  value       = aws_cloudwatch_log_group.publisher.name
}

output "scaling_policy_arn" {
  description = "ARN of the target tracking scaling policy."
  value       = aws_appautoscaling_policy.queue_depth.arn
}

output "min_capacity" {
  description = "Minimum Worker task count."
  value       = aws_appautoscaling_target.worker.min_capacity
}

output "max_capacity" {
  description = "Maximum Worker task count."
  value       = aws_appautoscaling_target.worker.max_capacity
}
