# Values for the staging Environment (Req 10.2). No credentials belong in this file.
project     = "awws"
environment = "staging"
owner       = "platform-team"
region      = "us-east-1"

# Network
vpc_cidr           = "10.20.0.0/16"
az_count           = 2
single_nat_gateway = true
alb_ingress_cidrs  = ["0.0.0.0/0"]
app_port           = 8000

# Public entry. Staging requires an ACM certificate: set it here or with
# TF_VAR_certificate_arn before deploying.
certificate_arn         = null
allowed_hosts           = ["api.staging.example.com"]
alb_deletion_protection = false

# Images, object store, secrets
image_tag                    = "latest"
ecr_max_image_count          = 20
ecr_force_delete             = true
s3_lifecycle_days            = 30
s3_force_destroy             = true
secrets_recovery_window_days = 7

database = {
  engine_version         = "17"
  parameter_group_family = "postgres17"
  instance_class         = "db.t4g.small"
  allocated_storage      = 20
  max_allocated_storage  = 100
  db_name                = "watermark"
  master_username        = "watermark"
  multi_az               = false
  backup_retention_days  = 3
  deletion_protection    = false
  skip_final_snapshot    = true
}

# Single node is accepted outside prod (Req 10.19).
redis = {
  node_type                  = "cache.t4g.small"
  engine_version             = "7.1"
  parameter_group_name       = "default.redis7"
  num_cache_clusters         = 1
  multi_az_enabled           = false
  automatic_failover_enabled = false
  snapshot_retention_limit   = 0
  snapshot_window            = "02:00-03:00"
  maintenance_window         = "sun:05:00-sun:06:00"
}

api = {
  cpu           = 512
  memory        = 1024
  desired_count = 1
}

worker = {
  cpu                          = 1024
  memory                       = 2048
  ephemeral_storage_gib        = 21
  min_capacity                 = 1
  max_capacity                 = 3
  target_queue_length_per_task = 5
}

log_retention_days  = 30
notification_emails = []

auth0_domain         = "REPLACE-staging-tenant.us.auth0.com"
auth0_api_audience   = "https://api.staging.example.com"
mobile_callback_urls = ["com.example.awws.staging://callback"]
mobile_logout_urls   = ["com.example.awws.staging://logout"]