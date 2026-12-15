# Only ARNs and names are exported. Secret values never appear in outputs (Req 10.6).
output "secret_arns" {
  description = "Map of secret name to secret ARN. Use as the valueFrom of an ECS secret."
  value       = { for k, s in aws_secretsmanager_secret.this : k => s.arn }
}
output "secret_names" {
  description = "Map of secret name to full Secrets Manager name."
  value       = { for k, s in aws_secretsmanager_secret.this : k => s.name }
}
