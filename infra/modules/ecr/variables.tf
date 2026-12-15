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

variable "repository_names" {
  description = "Repository suffixes to create, for example [\"api\", \"worker\"]. Full name is project/environment/suffix."
  type        = list(string)

  validation {
    condition     = length(var.repository_names) > 0 && alltrue([for n in var.repository_names : can(regex("^[a-z0-9]+([._-][a-z0-9]+)*$", n))])
    error_message = "repository_names must be a non-empty list of lowercase names (letters, digits, '.', '_', '-')."
  }
}

variable "max_image_count" {
  description = "Number of most recent images kept per repository. Older images expire."
  type        = number

  validation {
    condition     = var.max_image_count >= 1
    error_message = "max_image_count must be at least 1."
  }
}

variable "untagged_expiry_days" {
  description = "Days after which untagged images expire."
  type        = number
  default     = 7
}

variable "force_delete" {
  description = "Delete repositories that still hold images when destroying. Keep false in prod."
  type        = bool
}

variable "kms_key_arn" {
  description = "KMS key for repository encryption. Null uses AES256."
  type        = string
  default     = null
}
