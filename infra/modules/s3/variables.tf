variable "environment" {
  description = "Environment name. Used for naming and the Environment tag."
  type        = string

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of: dev, staging, prod."
  }
}

variable "project" {
  description = "Project name. Used for the project tag."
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

variable "bucket_name" {
  description = "Globally unique bucket name."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$", var.bucket_name))
    error_message = "bucket_name must be 3-63 characters of lowercase letters, digits, '.' and '-'."
  }
}

variable "lifecycle_prefixes" {
  description = "Key prefixes whose objects expire after lifecycle_days."
  type        = list(string)

  validation {
    condition     = length(var.lifecycle_prefixes) > 0 && alltrue([for p in var.lifecycle_prefixes : endswith(p, "/")])
    error_message = "lifecycle_prefixes must be a non-empty list of prefixes that end with '/'."
  }
}

variable "lifecycle_days" {
  description = "Days after creation when objects under lifecycle_prefixes expire."
  type        = number

  validation {
    condition     = var.lifecycle_days >= 1
    error_message = "lifecycle_days must be at least 1."
  }
}

variable "abort_multipart_days" {
  description = "Days after which incomplete multipart uploads are aborted."
  type        = number
  default     = 1
}

variable "force_destroy" {
  description = "Delete the bucket even when it holds objects. Keep false in prod."
  type        = bool
}

variable "kms_key_arn" {
  description = "KMS key for default encryption. Null uses SSE-S3 (AES256)."
  type        = string
  default     = null
}
