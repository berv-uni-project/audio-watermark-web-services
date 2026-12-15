output "execution_role_arns" {
  description = "Map of service name to execution role ARN."
  value       = { for k, r in aws_iam_role.execution : k => r.arn }
}
output "task_role_arns" {
  description = "Map of service name to task role ARN."
  value       = { for k, r in aws_iam_role.task : k => r.arn }
}
output "task_role_names" {
  description = "Map of service name to task role name."
  value       = { for k, r in aws_iam_role.task : k => r.name }
}
