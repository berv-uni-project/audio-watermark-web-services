data "aws_caller_identity" "current" {}

locals {
  name = "${var.project}-${var.environment}"

  # Object_Store key prefixes used by the backend (api/routes_uploads.py, worker/processing.py).
  prefix_uploads    = "uploads/"
  prefix_references = "references/"
  prefix_results    = "results/"

  # Must equal the log group the ecs_service module creates: /ecs/<project>-<env>-<service>.
  log_group_names = { for s in ["api", "worker"] : s => "/ecs/${local.name}-${s}" }

  bucket_name = "${local.name}-${data.aws_caller_identity.current.account_id}-objects"

  # ElastiCache names the members <group id>-001, -002 and so on. Built from the settings so the
  # list is known at plan time.
  redis_node_ids = [for i in range(var.redis.num_cache_clusters) : format("%s-redis-%03d", local.name, i + 1)]

  common = {
    project     = var.project
    environment = var.environment
    owner       = var.owner
    extra_tags  = var.extra_tags
  }

  image = { for k, url in module.ecr.repository_urls : k => "${url}:${var.image_tag}" }

  db_secret_arn = module.rds.master_user_secret_arn
  app_secret_arns = [
    module.secrets.secret_arns["secret-key"],
    local.db_secret_arn,
  ]

  # The database password is read from the RDS managed secret at task launch. The API reads
  # DATABASE_URL, so the container entry must assemble it from these parts.
  shared_environment = {
    DEBUG                  = "false"
    LOG_LEVEL              = "INFO"
    AWS_REGION             = var.region
    S3_BUCKET              = module.s3.bucket_name
    REDIS_URL              = "rediss://${module.redis.primary_endpoint_address}:${module.redis.port}/0?ssl_cert_reqs=required"
    DB_HOST                = module.rds.address
    DB_PORT                = tostring(module.rds.port)
    DB_NAME                = module.rds.db_name
    TOKEN_ISSUER           = "https://${var.auth0_domain}/"
    TOKEN_AUDIENCE         = module.auth0.api_audience
    TOKEN_JWKS_URL         = "https://${var.auth0_domain}/.well-known/jwks.json"
    RETENTION_DAYS         = tostring(var.s3_lifecycle_days)
    LIFECYCLE_DAYS         = tostring(var.s3_lifecycle_days)
    SHUTDOWN_GRACE_SECONDS = "30"
  }

  shared_secrets = {
    SECRET_KEY  = module.secrets.secret_arns["secret-key"]
    DB_USERNAME = "${local.db_secret_arn}:username::"
    DB_PASSWORD = "${local.db_secret_arn}:password::"
  }
}

# ---- Protected prod resources. A resource that carries prevent_destroy makes any plan that
# removes it fail before anything is changed, so a plain destroy of prod is refused. The
# Makefile destroy target removes only the compute of prod through -target (Req 10.4).
# The data stores also protect themselves: RDS and the load balancer have deletion protection,
# and the bucket, the repositories and the secrets are kept by the settings in
# infra/envs/prod/terraform.tfvars.
resource "terraform_data" "prod_protection" {
  count = var.environment == "prod" ? 1 : 0

  input = "Environment ${var.environment} is protected. Use make destroy ENV=prod to stop compute only."

  lifecycle {
    prevent_destroy = true
  }
}

# ---- Network
module "network" {
  source = "../modules/network"

  project            = local.common.project
  environment        = local.common.environment
  owner              = local.common.owner
  extra_tags         = local.common.extra_tags
  vpc_cidr           = var.vpc_cidr
  az_count           = var.az_count
  single_nat_gateway = var.single_nat_gateway
  app_port           = var.app_port
  alb_ingress_cidrs  = var.alb_ingress_cidrs
}

# Security group of the queue length publisher Lambda (autoscaling module).
resource "aws_security_group" "queue_publisher" {
  name_prefix = "${local.name}-queue-publisher-"
  description = "Queue length publisher Lambda"
  vpc_id      = module.network.vpc_id

  tags = merge(var.extra_tags, {
    Name        = "${local.name}-queue-publisher"
    Environment = var.environment
    project     = var.project
    owner       = var.owner
  })

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_egress_rule" "publisher_to_redis" {
  security_group_id            = aws_security_group.queue_publisher.id
  description                  = "Publisher to Redis"
  ip_protocol                  = "tcp"
  from_port                    = module.redis.port
  to_port                      = module.redis.port
  referenced_security_group_id = module.network.redis_security_group_id
}

# CloudWatch PutMetricData goes through the NAT gateway of the private subnets.
resource "aws_vpc_security_group_egress_rule" "publisher_to_cloudwatch" {
  security_group_id = aws_security_group.queue_publisher.id
  description       = "Publisher to CloudWatch over HTTPS"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}

# The Redis security group admits the publisher in addition to the application tasks.
resource "aws_vpc_security_group_ingress_rule" "redis_from_publisher" {
  security_group_id            = module.network.redis_security_group_id
  description                  = "Redis from the queue length publisher"
  ip_protocol                  = "tcp"
  from_port                    = module.redis.port
  to_port                      = module.redis.port
  referenced_security_group_id = aws_security_group.queue_publisher.id
}

# ---- Registry, object store, secrets
module "ecr" {
  source = "../modules/ecr"

  project          = local.common.project
  environment      = local.common.environment
  owner            = local.common.owner
  extra_tags       = local.common.extra_tags
  repository_names = ["api", "worker"]
  max_image_count  = var.ecr_max_image_count
  force_delete     = var.ecr_force_delete
}

module "s3" {
  source = "../modules/s3"

  project            = local.common.project
  environment        = local.common.environment
  owner              = local.common.owner
  extra_tags         = local.common.extra_tags
  bucket_name        = local.bucket_name
  lifecycle_prefixes = [local.prefix_uploads, local.prefix_results]
  lifecycle_days     = var.s3_lifecycle_days
  force_destroy      = var.s3_force_destroy
}

module "secrets" {
  source = "../modules/secrets"

  project              = local.common.project
  environment          = local.common.environment
  owner                = local.common.owner
  extra_tags           = local.common.extra_tags
  generated_secrets    = ["secret-key"]
  recovery_window_days = var.secrets_recovery_window_days
}

# ---- Data stores
module "rds" {
  source = "../modules/rds"

  project                = local.common.project
  environment            = local.common.environment
  owner                  = local.common.owner
  extra_tags             = local.common.extra_tags
  subnet_ids             = module.network.private_subnet_ids
  security_group_ids     = [module.network.rds_security_group_id]
  engine_version         = var.database.engine_version
  parameter_group_family = var.database.parameter_group_family
  instance_class         = var.database.instance_class
  allocated_storage      = var.database.allocated_storage
  max_allocated_storage  = var.database.max_allocated_storage
  db_name                = var.database.db_name
  master_username        = var.database.master_username
  multi_az               = var.database.multi_az
  backup_retention_days  = var.database.backup_retention_days
  deletion_protection    = var.database.deletion_protection
  skip_final_snapshot    = var.database.skip_final_snapshot
}

module "redis" {
  source = "../modules/elasticache"

  project            = local.common.project
  owner              = local.common.owner
  extra_tags         = local.common.extra_tags
  subnet_ids         = module.network.private_subnet_ids
  security_group_ids = [module.network.redis_security_group_id]
  redis              = merge(var.redis, { environment = var.environment })
}

# ---- Identity and access
module "iam" {
  source = "../modules/iam"

  project                     = local.common.project
  environment                 = local.common.environment
  owner                       = local.common.owner
  extra_tags                  = local.common.extra_tags
  bucket_arn                  = module.s3.bucket_arn
  redis_replication_group_arn = module.redis.replication_group_arn
  ecr_repository_arns         = values(module.ecr.repository_arns)

  services = {
    api = {
      bucket_read_prefixes   = [local.prefix_uploads, local.prefix_references, local.prefix_results]
      bucket_write_prefixes  = [local.prefix_uploads, local.prefix_references]
      bucket_delete_prefixes = [local.prefix_references]
      secret_arns            = local.app_secret_arns
      redis_access           = true
      log_group_name         = local.log_group_names["api"]
    }
    worker = {
      bucket_read_prefixes  = [local.prefix_uploads, local.prefix_references]
      bucket_write_prefixes = [local.prefix_results]
      secret_arns           = local.app_secret_arns
      redis_access          = true
      log_group_name        = local.log_group_names["worker"]
    }
  }
}

module "auth0" {
  source = "../modules/auth0"

  environment          = var.environment
  api_audience         = var.auth0_api_audience
  mobile_callback_urls = var.mobile_callback_urls
  mobile_logout_urls   = var.mobile_logout_urls
}

# ---- Load balancer and services
module "alb" {
  source = "../modules/alb"

  project             = local.common.project
  environment         = local.common.environment
  owner               = local.common.owner
  extra_tags          = local.common.extra_tags
  vpc_id              = module.network.vpc_id
  subnet_ids          = module.network.public_subnet_ids
  security_group_ids  = [module.network.alb_security_group_id]
  target_port         = var.app_port
  certificate_arn     = var.certificate_arn
  deletion_protection = var.alb_deletion_protection
}

module "api_service" {
  source = "../modules/ecs_service"

  project            = local.common.project
  environment        = local.common.environment
  owner              = local.common.owner
  extra_tags         = local.common.extra_tags
  service_name       = "api"
  container_insights = true # The autoscaling and monitoring modules read Container Insights metrics.
  image              = local.image["api"]
  cpu                = var.api.cpu
  memory             = var.api.memory
  desired_count      = var.api.desired_count
  container_port     = var.app_port
  target_group_arn   = module.alb.target_group_arn
  listener_arns      = module.alb.listener_arns
  subnet_ids         = module.network.private_subnet_ids
  security_group_ids = [module.network.app_security_group_id]
  execution_role_arn = module.iam.execution_role_arns["api"]
  task_role_arn      = module.iam.task_role_arns["api"]
  log_retention_days = var.log_retention_days

  container_health_check_command = [
    "CMD", "python", "-c",
    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:${var.app_port}/health/live', timeout=3)",
  ]

  environment_variables = merge(local.shared_environment, {
    PORT                = tostring(var.app_port)
    ALLOWED_HOSTS       = join(",", var.allowed_hosts)
    FORWARDED_ALLOW_IPS = "*" # Only the load balancer can reach the tasks (app security group).
  })
  secret_variables = local.shared_secrets
}

module "worker_service" {
  source = "../modules/ecs_service"

  project               = local.common.project
  environment           = local.common.environment
  owner                 = local.common.owner
  extra_tags            = local.common.extra_tags
  service_name          = "worker"
  create_cluster        = false
  cluster_arn           = module.api_service.cluster_arn
  image                 = local.image["worker"]
  cpu                   = var.worker.cpu
  memory                = var.worker.memory
  ephemeral_storage_gib = var.worker.ephemeral_storage_gib
  desired_count         = var.worker.min_capacity
  subnet_ids            = module.network.private_subnet_ids
  security_group_ids    = [module.network.app_security_group_id]
  execution_role_arn    = module.iam.execution_role_arns["worker"]
  task_role_arn         = module.iam.task_role_arns["worker"]
  log_retention_days    = var.log_retention_days

  container_health_check_command = ["CMD", "python", "-m", "worker.health"]

  environment_variables = local.shared_environment
  secret_variables      = local.shared_secrets
}

# ---- Scaling and monitoring
module "autoscaling" {
  source = "../modules/autoscaling"

  project                      = local.common.project
  environment                  = local.common.environment
  owner                        = local.common.owner
  extra_tags                   = local.common.extra_tags
  cluster_name                 = module.api_service.cluster_name
  service_name                 = module.worker_service.service_name
  min_capacity                 = var.worker.min_capacity
  max_capacity                 = var.worker.max_capacity
  target_queue_length_per_task = var.worker.target_queue_length_per_task
  redis_host                   = module.redis.primary_endpoint_address
  redis_port                   = module.redis.port
  subnet_ids                   = module.network.private_subnet_ids
  security_group_ids           = [aws_security_group.queue_publisher.id]
  log_retention_days           = var.log_retention_days

  depends_on = [aws_vpc_security_group_ingress_rule.redis_from_publisher]
}

module "monitoring" {
  source = "../modules/monitoring"

  project                  = local.common.project
  environment              = local.common.environment
  owner                    = local.common.owner
  extra_tags               = local.common.extra_tags
  notification_emails      = var.notification_emails
  worker_log_group_name    = module.worker_service.log_group_name
  alb_arn_suffix           = module.alb.arn_suffix
  target_group_arn_suffix  = module.alb.target_group_arn_suffix
  cluster_name             = module.api_service.cluster_name
  db_instance_identifier   = module.rds.instance_identifier
  db_allocated_storage_gib = var.database.allocated_storage
  redis_node_ids           = local.redis_node_ids
  queue_metric             = module.autoscaling.queue_metric

  ecs_service_names = {
    api    = module.api_service.service_name
    worker = module.worker_service.service_name
  }
}
