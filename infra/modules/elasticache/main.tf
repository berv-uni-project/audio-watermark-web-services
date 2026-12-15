locals {
  environment = var.redis.environment
  name        = "${var.project}-${local.environment}"

  tags = merge(var.extra_tags, {
    Environment = local.environment
    project     = var.project
    owner       = var.owner
  })
}

resource "aws_elasticache_subnet_group" "this" {
  name       = "${local.name}-redis"
  subnet_ids = var.subnet_ids

  tags = merge(local.tags, { Name = "${local.name}-redis" })
}

resource "aws_elasticache_replication_group" "this" {
  replication_group_id = "${local.name}-redis"
  description          = "Celery broker, result backend and rate limiter for ${local.name}"

  engine               = "redis"
  engine_version       = var.redis.engine_version
  node_type            = var.redis.node_type
  parameter_group_name = var.redis.parameter_group_name
  port                 = 6379

  num_cache_clusters         = var.redis.num_cache_clusters
  multi_az_enabled           = var.redis.multi_az_enabled
  automatic_failover_enabled = var.redis.automatic_failover_enabled

  subnet_group_name  = aws_elasticache_subnet_group.this.name
  security_group_ids = var.security_group_ids

  at_rest_encryption_enabled = true
  transit_encryption_enabled = true

  # ElastiCache for Redis persists through RDB snapshots. It does not offer append-only file.
  snapshot_retention_limit = var.redis.snapshot_retention_limit
  snapshot_window          = var.redis.snapshot_retention_limit > 0 ? var.redis.snapshot_window : null
  maintenance_window       = var.redis.maintenance_window

  auto_minor_version_upgrade = true
  apply_immediately          = local.environment != "prod"

  tags = merge(local.tags, { Name = "${local.name}-redis" })
}
