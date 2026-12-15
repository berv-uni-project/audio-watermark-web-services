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
variable "generated_secrets" {
  description = "Names of secrets whose value Terraform generates randomly (for example \"secret-key\"). The value is held in the encrypted state backend and is never output."
  type        = set(string)
  default     = []
}
variable "external_secrets" {
  description = "Names of secrets that are created empty and filled outside Terraform (for example third-party client secrets). A task that references one fails to start until a value is set."
  type        = set(string)
  default     = []
}
variable "generated_length" {
  description = "Length of generated secret values."
  type        = number
  default     = 64
  validation {
    condition     = var.generated_length >= 32 && var.generated_length <= 128
    error_message = "generated_length must be between 32 and 128."
  }
}
variable "recovery_window_days" {
  description = "Days a deleted secret stays recoverable. Use 0 for immediate deletion in dev. prod requires at least 7."
  type        = number
  default     = 7
  validation {
    condition     = var.recovery_window_days == 0 || (var.recovery_window_days >= 7 && var.recovery_window_days <= 30)
    error_message = "recovery_window_days must be 0 or between 7 and 30."
  }
}
variable "kms_key_arn" {
  description = "KMS key that encrypts the secrets. Null uses the AWS managed aws/secretsmanager key."
  type        = string
  default     = null
}
