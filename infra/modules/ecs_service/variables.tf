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
variable "service_name" {
  description = "Service name, for example \"api\" or \"worker\"."
  type        = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,30}$", var.service_name))
    error_message = "service_name must be lowercase letters, digits and '-', start with a letter, and be at most 31 characters."
  }
}
variable "cluster_arn" {
  description = "ECS cluster to run in. Null creates a cluster named <project>-<environment>. Pass the first service's cluster_arn output to the others."
  type        = string
  default     = null
}
variable "create_cluster" {
  description = "Create the cluster (true) or run in cluster_arn (false). Null creates it when cluster_arn is null. Set false explicitly when cluster_arn comes from another resource, because its null-ness is unknown at plan time."
  type        = bool
  default     = null
}

variable "image" {
  description = "Container image URI including tag or digest."
  type        = string
}
variable "command" {
  description = "Container command override, for example the Celery worker command. Null uses the image default."
  type        = list(string)
  default     = null
}
variable "cpu" {
  description = "Task CPU units (Fargate sizes: 256, 512, 1024, 2048, 4096)."
  type        = number
}
variable "memory" {
  description = "Task memory in MiB."
  type        = number
}
variable "cpu_architecture" {
  description = "X86_64 or ARM64."
  type        = string
  default     = "X86_64"
  validation {
    condition     = contains(["X86_64", "ARM64"], var.cpu_architecture)
    error_message = "cpu_architecture must be X86_64 or ARM64."
  }
}
variable "desired_count" {
  description = "Initial task count. Application Auto Scaling owns the value afterwards."
  type        = number
  default     = 1
}
variable "container_port" {
  description = "Port the container listens on. Null for services without an HTTP port (Worker)."
  type        = number
  default     = null
}
variable "target_group_arn" {
  description = "ALB target group to register with. Requires container_port."
  type        = string
  default     = null
}
variable "listener_arns" {
  description = "Listener ARNs the service waits for before it registers targets."
  type        = list(string)
  default     = []
}
variable "health_check_grace_seconds" {
  description = "Grace period before ALB health checks can fail a new task. Only used with a target group."
  type        = number
  default     = 60
}
variable "container_health_check_command" {
  description = "Container health check command (CMD form), for example [\"CMD-SHELL\", \"curl -f http://localhost:8000/health/live || exit 1\"]. Null disables it."
  type        = list(string)
  default     = null
}
variable "subnet_ids" {
  description = "Private subnet IDs for the tasks."
  type        = list(string)
}
variable "security_group_ids" {
  description = "Security groups attached to the tasks."
  type        = list(string)
}
variable "execution_role_arn" {
  description = "Execution role from the iam module."
  type        = string
}
variable "task_role_arn" {
  description = "Task role from the iam module."
  type        = string
}
variable "environment_variables" {
  description = "Plain environment variables. Do not put secrets here: keys that look like secrets are rejected. The public token validation settings TOKEN_ISSUER, TOKEN_AUDIENCE, TOKEN_JWKS_URL, TOKEN_SUBJECT_CLAIM and TOKEN_SCOPE_CLAIM are allowed."
  type        = map(string)
  default     = {}
  validation {
    condition = alltrue([
      for k in keys(var.environment_variables) :
      !can(regex("(?i)(PASSWORD|SECRET|TOKEN|PRIVATE|API_?KEY|CREDENTIAL)", k)) ||
      contains(["TOKEN_ISSUER", "TOKEN_AUDIENCE", "TOKEN_JWKS_URL", "TOKEN_SUBJECT_CLAIM", "TOKEN_SCOPE_CLAIM"], k)
    ])
    error_message = "environment_variables must not hold secrets. Move keys containing PASSWORD, SECRET, TOKEN, PRIVATE, API_KEY or CREDENTIAL to secret_variables."
  }
}
variable "secret_variables" {
  description = "Map of environment variable name to Secrets Manager valueFrom (secret ARN, or <arn>:<json-key>:: for a JSON field). ECS injects them at launch."
  type        = map(string)
  default     = {}
}
variable "log_retention_days" {
  description = "Retention of the service log group."
  type        = number
  default     = 30
}
variable "log_kms_key_arn" {
  description = "KMS key for the log group. Null uses the default CloudWatch Logs encryption."
  type        = string
  default     = null
}
variable "stop_timeout_seconds" {
  description = "Seconds ECS waits after SIGTERM before SIGKILL (max 120). Keep above SHUTDOWN_GRACE_SECONDS."
  type        = number
  default     = 60
  validation {
    condition     = var.stop_timeout_seconds >= 1 && var.stop_timeout_seconds <= 120
    error_message = "stop_timeout_seconds must be between 1 and 120."
  }
}
variable "read_only_root_filesystem" {
  description = "Mount the container root filesystem read-only. Tasks get an ephemeral /tmp volume."
  type        = bool
  default     = true
}
variable "ephemeral_storage_gib" {
  description = "Fargate ephemeral storage in GiB (21 to 200). The Worker holds audio in /tmp."
  type        = number
  default     = 21
  validation {
    condition     = var.ephemeral_storage_gib >= 21 && var.ephemeral_storage_gib <= 200
    error_message = "ephemeral_storage_gib must be between 21 and 200."
  }
}
variable "container_insights" {
  description = "Enable Container Insights on a cluster this module creates."
  type        = bool
  default     = true
}
