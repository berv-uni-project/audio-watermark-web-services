output "sns_topic_arn" {
  description = "ARN of the alarm notification topic. Add other subscribers or alarm actions to it."
  value       = aws_sns_topic.alarms.arn
}

output "alarm_names" {
  description = "Names of all alarms created by this module."
  value = concat(
    [
      aws_cloudwatch_metric_alarm.api_5xx.alarm_name,
      aws_cloudwatch_metric_alarm.job_failure_rate.alarm_name,
      aws_cloudwatch_metric_alarm.queue_depth.alarm_name,
      aws_cloudwatch_metric_alarm.db_cpu.alarm_name,
      aws_cloudwatch_metric_alarm.db_storage.alarm_name,
    ],
    [for a in aws_cloudwatch_metric_alarm.redis_memory : a.alarm_name],
    [for a in aws_cloudwatch_metric_alarm.restart_loop : a.alarm_name],
  )
}
