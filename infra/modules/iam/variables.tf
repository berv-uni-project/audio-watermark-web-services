variable "environment" {
  description = "Environment name. Used for naming and the Environment tag."
  type        = string
  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of: dev, staging, prod."
  }
}
variable "project" {
  description = "Project name. Used for naming and the project tag."
  type        = string
}
variable "owner" {
  description = "Owner of the resources. Used for the owner tag."
  type        = string
}
variable "extra_tags" {
  description = "Additional tags merged under the mandatory Environment, project and owner tags."
  type        = map(string)
  default     = {}
}
variable "services" {
  description = <<-EOT
    Per-service access, keyed by service name ("api", "worker"). Each service gets its own
    execution role and task role. Nothing is granted unless it is listed here.
    - bucket_read_prefixes / bucket_write_prefixes / bucket_delete_prefixes: Object_Store key prefixes
      (end with "/") the task may read, write, or delete. No access outside them.
    - secret_arns: Secrets Manager secrets ECS injects at launch (own database secret and own app secrets).
    - redis_access: allow elasticache:Connect on this Environment's replication group only.
    - log_group_name: CloudWatch log group the execution role may write to.
  EOT
  type = map(object({
    bucket_read_prefixes   = optional(list(string), [])
    bucket_write_prefixes  = optional(list(string), [])
    bucket_delete_prefixes = optional(list(string), [])
    secret_arns            = optional(list(string), [])
    redis_access           = optional(bool, false)
    log_group_name         = string
  }))
  validation {
    condition = alltrue(flatten([
      for s in values(var.services) : [
        for p in concat(s.bucket_read_prefixes, s.bucket_write_prefixes, s.bucket_delete_prefixes) :
        length(p) > 1 && endswith(p, "/") && !startswith(p, "/") && !strcontains(p, "*")
      ]
    ]))
    error_message = "Bucket prefixes must be non-empty, end with '/', not start with '/', and contain no wildcard."
  }
  validation {
    condition = alltrue(flatten([
      for s in values(var.services) : [for a in s.secret_arns : a != "*" && !strcontains(a, "*")]
    ]))
    error_message = "secret_arns must list exact secret ARNs, without wildcards."
  }
}
variable "bucket_arn" {
  description = "ARN of this Environment's bucket."
  type        = string
}
variable "redis_replication_group_arn" {
  description = "ARN of this Environment's Redis replication group. Required when a service sets redis_access."
  type        = string
  default     = null
}
variable "ecr_repository_arns" {
  description = "ARNs of the ECR repositories the execution roles may pull from."
  type        = list(string)
}
variable "kms_key_arn" {
  description = "KMS key that encrypts the secrets. Null when the AWS managed key is used."
  type        = string
  default     = null
}
