variable "environment" {
  description = "Environment name. Used for naming, the Environment tag and the prod guard rails."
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

variable "subnet_ids" {
  description = "Private subnet IDs for the DB subnet group (at least two availability zones)."
  type        = list(string)

  validation {
    condition     = length(var.subnet_ids) >= 2
    error_message = "subnet_ids must contain at least two subnets in different availability zones."
  }
}

variable "security_group_ids" {
  description = "Security groups attached to the instance."
  type        = list(string)
}

variable "engine_version" {
  description = "PostgreSQL engine version, for example \"16.4\"."
  type        = string
}

variable "parameter_group_family" {
  description = "Parameter group family matching engine_version, for example \"postgres16\"."
  type        = string
}

variable "instance_class" {
  description = "DB instance class."
  type        = string
}

variable "allocated_storage" {
  description = "Initial storage in GiB."
  type        = number
}

variable "max_allocated_storage" {
  description = "Upper limit in GiB for storage autoscaling. Use 0 to disable autoscaling."
  type        = number
  default     = 0
}

variable "db_name" {
  description = "Name of the initial database."
  type        = string
}

variable "master_username" {
  description = "Master user name. The password is generated and held by RDS in Secrets Manager."
  type        = string
}

variable "multi_az" {
  description = "Create a standby in a second availability zone."
  type        = bool
}

variable "backup_retention_days" {
  description = "Days of automated backups. prod requires at least 7."
  type        = number

  validation {
    condition     = var.backup_retention_days >= 0 && var.backup_retention_days <= 35
    error_message = "backup_retention_days must be between 0 and 35."
  }
}

variable "backup_window" {
  description = "Daily backup window in UTC (hh:mm-hh:mm)."
  type        = string
  default     = "03:00-04:00"
}

variable "maintenance_window" {
  description = "Weekly maintenance window in UTC (ddd:hh:mm-ddd:hh:mm)."
  type        = string
  default     = "sun:04:30-sun:05:30"
}

variable "deletion_protection" {
  description = "Block deletion of the instance. prod requires true."
  type        = bool
}

variable "skip_final_snapshot" {
  description = "Skip the final snapshot on deletion. prod requires false."
  type        = bool
}

variable "kms_key_arn" {
  description = "KMS key for storage encryption. Null uses the AWS managed RDS key."
  type        = string
  default     = null
}
