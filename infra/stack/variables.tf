# Every Environment-specific value is a variable here and a value in infra/envs/<env>/terraform.tfvars
# (Req 10.2, 10.22). Nothing has a default that would silently pick an Environment.

variable "project" {
  description = "Project name. Used for naming and the project tag."
  type        = string
}

variable "environment" {
  description = "Environment name. Must match the infra/envs/<env> folder that supplies the values."
  type        = string
  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of: dev, staging, prod."
  }
}

variable "owner" {
  description = "Owner tag value."
  type        = string
}

variable "region" {
  description = "AWS region."
  type        = string
}

variable "extra_tags" {
  description = "Additional tags merged under Environment, project and owner."
  type        = map(string)
  default     = {}
}

# ---- Network
variable "vpc_cidr" {
  description = "VPC CIDR block."
  type        = string
}

variable "az_count" {
  description = "Availability zones to span. RDS and the load balancer need at least 2."
  type        = number
}

variable "single_nat_gateway" {
  description = "One shared NAT gateway instead of one per zone. The private subnets (tasks and the queue length publisher) reach ECR, Secrets Manager and CloudWatch through it."
  type        = bool
}

variable "alb_ingress_cidrs" {
  description = "CIDR blocks allowed to reach the load balancer."
  type        = list(string)
}

variable "app_port" {
  description = "Container port of the API."
  type        = number
}

# ---- Public entry
variable "certificate_arn" {
  description = "ACM certificate for the HTTPS listener. Required in staging and prod."
  type        = string
  default     = null
}

variable "allowed_hosts" {
  description = "Host names the API accepts (ALLOWED_HOSTS), for example the public domain."
  type        = list(string)
}

variable "alb_deletion_protection" {
  description = "Block deletion of the load balancer. prod requires true."
  type        = bool
}

# ---- Registry and images
variable "image_tag" {
  description = "Tag of the API and Worker images in ECR. Push the images before the first deploy of the services."
  type        = string
}

variable "ecr_max_image_count" {
  description = "Most recent images kept per repository."
  type        = number
}

variable "ecr_force_delete" {
  description = "Delete repositories that still hold images on destroy. Keep false in prod."
  type        = bool
}

# ---- Object store
variable "s3_lifecycle_days" {
  description = "Days after which objects under uploads/ and results/ expire."
  type        = number
}

variable "s3_force_destroy" {
  description = "Delete the bucket even when it holds objects. Keep false in prod."
  type        = bool
}

# ---- Secrets
variable "secrets_recovery_window_days" {
  description = "Days a deleted secret stays recoverable. 0 deletes immediately. prod requires at least 7."
  type        = number
}

# ---- Database
variable "database" {
  description = "RDS for PostgreSQL settings."
  type = object({
    engine_version         = string
    parameter_group_family = string
    instance_class         = string
    allocated_storage      = number
    max_allocated_storage  = number
    db_name                = string
    master_username        = string
    multi_az               = bool
    backup_retention_days  = number
    deletion_protection    = bool
    skip_final_snapshot    = bool
  })
}

# ---- Redis. The environment is added from var.environment.
variable "redis" {
  description = "ElastiCache Redis settings. The elasticache module rejects a prod value without Multi-AZ, automatic failover and persistence (Req 10.17, 10.21)."
  type = object({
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
}

# ---- Services
variable "api" {
  description = "API service sizing."
  type = object({
    cpu           = number
    memory        = number
    desired_count = number
  })
}

variable "worker" {
  description = "Worker service sizing and Application Auto Scaling bounds (Req 10.13)."
  type = object({
    cpu                          = number
    memory                       = number
    ephemeral_storage_gib        = number
    min_capacity                 = number
    max_capacity                 = number
    target_queue_length_per_task = number
  })
  validation {
    condition     = var.worker.min_capacity >= 1 && var.worker.max_capacity >= var.worker.min_capacity
    error_message = "worker.min_capacity must be at least 1 and worker.max_capacity must not be below it."
  }
}

variable "log_retention_days" {
  description = "Retention of the service and publisher log groups."
  type        = number
}

# ---- Monitoring
variable "notification_emails" {
  description = "Addresses subscribed to the alarm topic."
  type        = list(string)
}

# ---- Auth0 (Req 3.9)
variable "auth0_domain" {
  description = "Auth0 tenant domain, for example example.eu.auth0.com. Not a secret."
  type        = string
}

variable "auth0_api_audience" {
  description = "Auth0 API identifier. The API validates it as TOKEN_AUDIENCE."
  type        = string
}

variable "mobile_callback_urls" {
  description = "Allowed Mobile_App callback URLs."
  type        = list(string)
}

variable "mobile_logout_urls" {
  description = "Allowed Mobile_App logout URLs."
  type        = list(string)
  default     = []
}
