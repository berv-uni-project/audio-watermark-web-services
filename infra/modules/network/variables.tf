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

variable "vpc_cidr" {
  description = "CIDR block of the VPC."
  type        = string

  validation {
    condition     = can(cidrhost(var.vpc_cidr, 0))
    error_message = "vpc_cidr must be a valid IPv4 CIDR block."
  }
}

variable "az_count" {
  description = "Number of availability zones to span. Use at least 2 where Multi-AZ is required."
  type        = number

  validation {
    condition     = var.az_count >= 1 && var.az_count <= 6
    error_message = "az_count must be between 1 and 6."
  }
}

variable "subnet_newbits" {
  description = "Extra prefix bits added to vpc_cidr for each subnet (passed to cidrsubnet)."
  type        = number
  default     = 4
}

variable "single_nat_gateway" {
  description = "Use one shared NAT gateway instead of one per availability zone."
  type        = bool
}

variable "app_port" {
  description = "Container port that the load balancer forwards to."
  type        = number

  validation {
    condition     = var.app_port >= 1 && var.app_port <= 65535
    error_message = "app_port must be a valid TCP port."
  }
}

variable "alb_listener_ports" {
  description = "TCP ports the load balancer accepts from alb_ingress_cidrs."
  type        = list(number)
  default     = [80, 443]
}

variable "alb_ingress_cidrs" {
  description = "CIDR blocks allowed to reach the load balancer."
  type        = list(string)
}

variable "postgres_port" {
  description = "PostgreSQL port opened from the application security group."
  type        = number
  default     = 5432
}

variable "redis_port" {
  description = "Redis port opened from the application security group."
  type        = number
  default     = 6379
}
