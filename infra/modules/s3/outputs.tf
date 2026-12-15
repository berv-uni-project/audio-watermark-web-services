output "bucket_name" {
  description = "Bucket name."
  value       = aws_s3_bucket.this.id
}

output "bucket_arn" {
  description = "Bucket ARN."
  value       = aws_s3_bucket.this.arn
}

output "lifecycle_prefixes" {
  description = "Prefixes that carry an expiration rule."
  value       = var.lifecycle_prefixes
}

output "lifecycle_days" {
  description = "Expiration age in days for the lifecycle prefixes."
  value       = var.lifecycle_days
}
