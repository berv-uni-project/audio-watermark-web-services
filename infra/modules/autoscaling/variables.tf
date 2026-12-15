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

# ---- Service to scale (Req 10.13)

variable "cluster_name" {
  description = "ECS cluster name (ecs_service module output cluster_name)."
  type        = string
}

variable "service_name" {
  description = "ECS service name to scale, the Worker (ecs_service module output service_name)."
  type        = string
}

variable "min_capacity" {
  description = "Minimum Worker task count. At least 1, so the running-task metric always exists."
  type        = number
  default     = 1
  validation {
    condition     = var.min_capacity >= 1 && floor(var.min_capacity) == var.min_capacity
    error_message = "min_capacity must be a whole number of at least 1."
  }
}

variable "max_capacity" {
  description = "Maximum Worker task count."
  type        = number
  default     = 4
  validation {
    condition     = floor(var.max_capacity) == var.max_capacity
    error_message = "max_capacity must be a whole number."
  }
}

variable "target_queue_length_per_task" {
  description = "Target number of queued Jobs per running Worker task. Scaling keeps queue length divided by running tasks near this value."
  type        = number
  default     = 5
  validation {
    condition     = var.target_queue_length_per_task > 0
    error_message = "target_queue_length_per_task must be greater than 0."
  }
}

variable "scale_out_cooldown_seconds" {
  description = "Seconds to wait after a scale-out before another scale-out."
  type        = number
  default     = 60
  validation {
    condition     = var.scale_out_cooldown_seconds >= 0
    error_message = "scale_out_cooldown_seconds must not be negative."
  }
}

variable "scale_in_cooldown_seconds" {
  description = "Seconds to wait after a scale-in before another scale-in. Keep it long, a scale-in stops tasks that may be processing a Job."
  type        = number
  default     = 300
  validation {
    condition     = var.scale_in_cooldown_seconds >= 0
    error_message = "scale_in_cooldown_seconds must not be negative."
  }
}

# ---- Queue length publisher

variable "redis_host" {
  description = "Redis primary endpoint host (elasticache module output primary_endpoint_address)."
  type        = string
}

variable "redis_port" {
  description = "Redis port (elasticache module output port)."
  type        = number
  default     = 6379
}

variable "redis_tls" {
  description = "Connect to Redis with TLS. The elasticache module enables in-transit encryption, so keep this true."
  type        = bool
  default     = true
}

variable "queue_name" {
  description = "Redis list that holds the Worker queue. Matches QUEUE_NAME in backend/api/job_queue.py."
  type        = string
  default     = "default"
}

variable "metric_namespace" {
  description = "CloudWatch namespace of the queue length metric. Null uses <project>/<environment>/Queue."
  type        = string
  default     = null
}

variable "metric_name" {
  description = "Name of the queue length metric."
  type        = string
  default     = "QueueLength"
}

variable "subnet_ids" {
  description = "Private subnets for the publisher. They need a route to CloudWatch, through a NAT gateway or a monitoring VPC endpoint."
  type        = list(string)
  validation {
    condition     = length(var.subnet_ids) >= 1
    error_message = "subnet_ids must contain at least one subnet."
  }
}

variable "security_group_ids" {
  description = "Security groups of the publisher. The Redis security group must allow inbound from them on the Redis port."
  type        = list(string)
  validation {
    condition     = length(var.security_group_ids) >= 1
    error_message = "security_group_ids must contain at least one security group."
  }
}

variable "log_retention_days" {
  description = "Retention of the publisher's log group."
  type        = number
  default     = 30
}

variable "log_kms_key_arn" {
  description = "Customer managed KMS key for the publisher's log group. Null uses the CloudWatch Logs default encryption."
  type        = string
  default     = null
}
