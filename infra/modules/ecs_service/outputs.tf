output "cluster_arn" {
  description = "Cluster ARN. Pass it to the other services."
  value       = local.cluster_arn
}
output "cluster_name" {
  description = "Cluster name, used by Application Auto Scaling and alarms."
  value       = local.create_cl ? aws_ecs_cluster.this[0].name : element(split("/", var.cluster_arn), 1)
}
output "service_name" {
  description = "ECS service name."
  value       = aws_ecs_service.this.name
}
output "service_arn" {
  description = "ECS service ARN."
  value       = aws_ecs_service.this.id
}
output "task_definition_arn" {
  description = "Task definition ARN."
  value       = aws_ecs_task_definition.this.arn
}
output "log_group_name" {
  description = "Service log group name. The iam module's log_group_name must match."
  value       = aws_cloudwatch_log_group.this.name
}
