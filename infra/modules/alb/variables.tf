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
variable "vpc_id" {
  description = "VPC ID for the target group."
  type        = string
}
variable "subnet_ids" {
  description = "Public subnet IDs for the load balancer (at least two availability zones)."
  type        = list(string)
  validation {
    condition     = length(var.subnet_ids) >= 2
    error_message = "subnet_ids must contain at least two subnets in different availability zones."
  }
}
variable "security_group_ids" {
  description = "Security groups attached to the load balancer."
  type        = list(string)
}
variable "target_port" {
  description = "Port of the API container."
  type        = number
  default     = 8000
}
variable "health_check_path" {
  description = "Path the target group probes. Readiness checks the dependencies."
  type        = string
  default     = "/health/ready"
}
variable "certificate_arn" {
  description = "ACM certificate for the HTTPS listener. Required in staging and prod. When null (dev only) the listener serves plain HTTP."
  type        = string
  default     = null
}
variable "ssl_policy" {
  description = "TLS policy of the HTTPS listener."
  type        = string
  default     = "ELBSecurityPolicy-TLS13-1-2-2021-06"
}
variable "deregistration_delay_seconds" {
  description = "Time the target group waits before it removes a draining task. Keep at or above the Worker/API shutdown grace."
  type        = number
  default     = 30
}
variable "deletion_protection" {
  description = "Block deletion of the load balancer. prod requires true."
  type        = bool
}
variable "idle_timeout_seconds" {
  description = "Idle connection timeout."
  type        = number
  default     = 60
}
