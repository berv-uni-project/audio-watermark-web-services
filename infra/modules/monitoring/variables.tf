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

# ---- Notification (Req 15.3)

variable "notification_emails" {
  description = "Email addresses subscribed to the alarm topic. Each address must confirm the subscription. Empty creates the topic without subscribers."
  type        = list(string)
  default     = []
}

variable "sns_kms_key_arn" {
  description = "Customer managed KMS key for the topic. The key policy must allow cloudwatch.amazonaws.com to use it. Null leaves the topic unencrypted, because the AWS managed alias/aws/sns key cannot receive CloudWatch alarm messages."
  type        = string
  default     = null
}

# ---- Resources to watch. Log groups are created by the ecs_service module and only referenced here.

variable "worker_log_group_name" {
  description = "Worker log group, the log_group_name output of the ecs_service module. Metric filters on it count finished and failed Jobs."
  type        = string
}

variable "alb_arn_suffix" {
  description = "ALB ARN suffix (alb module output arn_suffix)."
  type        = string
}

variable "target_group_arn_suffix" {
  description = "API target group ARN suffix (alb module output target_group_arn_suffix)."
  type        = string
}

variable "cluster_name" {
  description = "ECS cluster name (ecs_service module output cluster_name)."
  type        = string
}

variable "ecs_service_names" {
  description = "Map of role to ECS service name for the restart-loop alarms, for example { api = \"awws-dev-api\", worker = \"awws-dev-worker\" }. Needs Container Insights on the cluster."
  type        = map(string)
}

variable "db_instance_identifier" {
  description = "RDS instance identifier (rds module output instance_identifier)."
  type        = string
}

variable "db_allocated_storage_gib" {
  description = "Allocated DB storage in GiB. The free-storage alarm threshold is a percentage of this value."
  type        = number
  validation {
    condition     = var.db_allocated_storage_gib > 0
    error_message = "db_allocated_storage_gib must be greater than 0."
  }
}

variable "redis_node_ids" {
  description = "Cache node IDs of the Redis replication group, for example [\"awws-dev-redis-001\"]. ElastiCache reports memory per node, so each node gets an alarm. Build the list from the group ID and num_cache_clusters so it is known at plan time."
  type        = list(string)
  validation {
    condition     = length(var.redis_node_ids) >= 1
    error_message = "redis_node_ids must contain at least one node."
  }
}

variable "queue_metric" {
  description = "Queue length metric written by the autoscaling module (its queue_metric output)."
  type = object({
    namespace   = string
    metric_name = string
    dimensions  = map(string)
  })
}

# ---- Thresholds

variable "thresholds" {
  description = <<-EOT
    Alarm thresholds.
      api_5xx_rate_percent      : target 5xx responses as a percentage of requests.
      api_min_requests          : requests per period below which the 5xx rate alarm stays quiet.
      job_failure_rate_percent  : failed Jobs as a percentage of finished plus failed Jobs.
      job_min_count             : Jobs per period below which the failure rate alarm stays quiet.
      queue_depth               : queued Jobs above which the queue depth alarm fires.
      db_cpu_percent            : RDS CPU utilisation.
      db_free_storage_percent   : alarm when free storage is below this percentage of allocated storage.
      redis_memory_percent      : ElastiCache DatabaseMemoryUsagePercentage.
      restart_loop_minutes      : minutes a service must run below its desired task count before the alarm fires.
  EOT
  type = object({
    api_5xx_rate_percent     = optional(number, 5)
    api_min_requests         = optional(number, 20)
    job_failure_rate_percent = optional(number, 20)
    job_min_count            = optional(number, 5)
    queue_depth              = optional(number, 100)
    db_cpu_percent           = optional(number, 80)
    db_free_storage_percent  = optional(number, 20)
    redis_memory_percent     = optional(number, 80)
    restart_loop_minutes     = optional(number, 5)
  })
  default = {}
  validation {
    condition = alltrue([
      var.thresholds.api_5xx_rate_percent > 0 && var.thresholds.api_5xx_rate_percent <= 100,
      var.thresholds.job_failure_rate_percent > 0 && var.thresholds.job_failure_rate_percent <= 100,
      var.thresholds.db_cpu_percent > 0 && var.thresholds.db_cpu_percent <= 100,
      var.thresholds.db_free_storage_percent > 0 && var.thresholds.db_free_storage_percent < 100,
      var.thresholds.redis_memory_percent > 0 && var.thresholds.redis_memory_percent <= 100,
      var.thresholds.queue_depth > 0,
      var.thresholds.api_min_requests >= 1,
      var.thresholds.job_min_count >= 1,
      var.thresholds.restart_loop_minutes >= 1,
    ])
    error_message = "Percent thresholds must be in (0, 100], queue_depth must be positive, minimum counts and restart_loop_minutes must be at least 1."
  }
}

variable "period_seconds" {
  description = "Evaluation period of the rate, CPU, storage, memory and queue alarms in seconds."
  type        = number
  default     = 300
  validation {
    condition     = contains([60, 300, 900, 3600], var.period_seconds)
    error_message = "period_seconds must be one of: 60, 300, 900, 3600."
  }
}

variable "evaluation_periods" {
  description = "Consecutive breaching periods before a rate, CPU, storage, memory or queue alarm fires."
  type        = number
  default     = 2
  validation {
    condition     = var.evaluation_periods >= 1
    error_message = "evaluation_periods must be at least 1."
  }
}
