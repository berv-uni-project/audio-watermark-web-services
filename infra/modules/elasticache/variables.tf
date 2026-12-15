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

variable "subnet_ids" {
  description = "Private subnet IDs for the cache subnet group."
  type        = list(string)
}

variable "security_group_ids" {
  description = "Security groups attached to the replication group."
  type        = list(string)
}

# The environment lives inside this object so that the validation blocks can read it together
# with the topology settings. Validation that reads a second variable is not portable to every
# OpenTofu release, so everything the prod rules need is in one variable.
variable "redis" {
  description = <<-EOT
    Redis replication group settings.
      environment                : dev, staging or prod. Also used for naming and the Environment tag.
      node_type                  : cache node type.
      engine_version             : Redis engine version.
      parameter_group_name       : cache parameter group, for example default.redis7.
      num_cache_clusters         : nodes in the group (primary plus replicas).
      multi_az_enabled           : place nodes in different availability zones.
      automatic_failover_enabled : promote a replica when the primary fails.
      snapshot_retention_limit   : days of daily RDB snapshots. 0 disables persistence.
      snapshot_window            : daily snapshot window in UTC.
      maintenance_window         : weekly maintenance window in UTC.
  EOT

  type = object({
    environment                = string
    node_type                  = string
    engine_version             = string
    parameter_group_name       = string
    num_cache_clusters         = number
    multi_az_enabled           = bool
    automatic_failover_enabled = bool
    snapshot_retention_limit   = number
    snapshot_window            = string
    maintenance_window         = string
  })

  validation {
    condition     = contains(["dev", "staging", "prod"], var.redis.environment)
    error_message = "redis.environment must be one of: dev, staging, prod."
  }

  validation {
    condition     = var.redis.num_cache_clusters >= 1 && var.redis.num_cache_clusters <= 6
    error_message = "redis.num_cache_clusters must be between 1 and 6."
  }

  validation {
    condition     = !var.redis.automatic_failover_enabled || var.redis.num_cache_clusters >= 2
    error_message = "redis.automatic_failover_enabled requires redis.num_cache_clusters of at least 2."
  }

  validation {
    condition     = !var.redis.multi_az_enabled || var.redis.automatic_failover_enabled
    error_message = "redis.multi_az_enabled requires redis.automatic_failover_enabled to be true."
  }

  validation {
    condition     = var.redis.environment != "prod" || var.redis.multi_az_enabled
    error_message = "In prod, redis.multi_az_enabled must be true (Multi-AZ replication group)."
  }

  validation {
    condition     = var.redis.environment != "prod" || var.redis.automatic_failover_enabled
    error_message = "In prod, redis.automatic_failover_enabled must be true."
  }

  validation {
    condition     = var.redis.environment != "prod" || var.redis.num_cache_clusters >= 2
    error_message = "In prod, redis.num_cache_clusters must be at least 2 (single-node Redis is not allowed)."
  }

  validation {
    condition     = var.redis.environment != "prod" || var.redis.snapshot_retention_limit >= 1
    error_message = "In prod, redis.snapshot_retention_limit must be at least 1 so that persistence is enabled."
  }

  validation {
    condition     = var.redis.snapshot_retention_limit >= 0 && var.redis.snapshot_retention_limit <= 35
    error_message = "redis.snapshot_retention_limit must be between 0 and 35."
  }
}
