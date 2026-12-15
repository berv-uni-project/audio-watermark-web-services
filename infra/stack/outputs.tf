# No secret value is exported (Req 10.6). ARNs, names and public identifiers only.

output "alb_dns_name" {
  description = "DNS name of the load balancer. Point the API domain at it."
  value       = module.alb.dns_name
}

output "ecr_repository_urls" {
  description = "Repository URLs to push the api and worker images to."
  value       = module.ecr.repository_urls
}

output "bucket_name" {
  description = "Object_Store bucket."
  value       = module.s3.bucket_name
}

output "rds_secret_arn" {
  description = "ARN of the RDS managed master user secret (ARN only)."
  value       = module.rds.master_user_secret_arn
}

output "redis_persistence" {
  description = "Redis persistence option applied (Req 10.18)."
  value       = module.redis.persistence_mode
}

output "alarm_topic_arn" {
  description = "SNS topic of the CloudWatch alarms."
  value       = module.monitoring.sns_topic_arn
}

output "auth0_api_audience" {
  description = "Auth0 API audience."
  value       = module.auth0.api_audience
}

output "auth0_mobile_client_id" {
  description = "Auth0 client ID of the Mobile_App (public identifier)."
  value       = module.auth0.mobile_client_id
}
