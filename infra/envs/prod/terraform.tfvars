# Values for the prod Environment (Req 10.2). No credentials belong in this file.
# Protected resources (Req 10.4, 10.12, 10.17, 10.18): RDS deletion protection, backups and a
# final snapshot, load balancer deletion protection, Multi-AZ Redis with failover and snapshots,
# a bucket and repositories that refuse to delete content, and secrets with a recovery window.
project     = "awws"
environment = "prod"
owner       = "platform-team"
region      = "us-east-1"

# Network. One NAT gateway per zone so the loss of a zone keeps the other zone's tasks online.
vpc_cidr           = "10.30.0.0/16"
az_count           = 2
single_nat_gateway = false
alb_ingress_cidrs  = ["0.0.0.0/0"]
app_port           = 8000

# Public entry. Prod requires an ACM certificate: set it here or with
# TF_VAR_certificate_arn before deploying.
certificate_arn         = null
allowed_hosts           = ["api.example.com"]
alb_deletion_protection = true

# Images, object store, secrets
image_tag                    = "latest"
ecr_max_image_count          = 30
ecr_force_delete             = false
s3_lifecycle_days            = 30
s3_force_destroy             = false
secrets_recovery_window_days = 30

database = {
  engine_version         = "17"
  parameter_group_family = "postgres17"
  instance_class         = "db.t4g.medium"
  allocated_storage      = 50
  max_allocated_storage  = 200
  db_name                = "watermark"
  master_username        = "watermark"
  multi_az               = true
  backup_retention_days  = 14
  deletion_protection    = true
  skip_final_snapshot    = false
}

# Multi-AZ replication group with automatic failover. ElastiCache for Redis persists through
# daily RDB snapshots (7 days kept). It has no append-only file option (Req 10.17, 10.18).
redis = {
  node_type                  = "cache.t4g.small"
  engine_version             = "7.1"
  parameter_group_name       = "default.redis7"
  num_cache_clusters         = 2
  multi_az_enabled           = true
  automatic_failover_enabled = true
  snapshot_retention_limit   = 7
  snapshot_window            = "02:00-03:00"
  maintenance_window         = "sun:05:00-sun:06:00"
}

api = {
  cpu           = 512
  memory        = 1024
  desired_count = 2
}

worker = {
  cpu                          = 2048
  memory                       = 4096
  ephemeral_storage_gib        = 30
  min_capacity                 = 2
  max_capacity                 = 10
  target_queue_length_per_task = 5
}

log_retention_days  = 90
notification_emails = []

auth0_domain         = "REPLACE-prod-tenant.us.auth0.com"
auth0_api_audience   = "https://api.example.com"
mobile_callback_urls = ["com.example.awws://callback"]
mobile_logout_urls   = ["com.example.awws://logout"]