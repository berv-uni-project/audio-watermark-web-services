output "primary_endpoint_address" {
  description = "Primary endpoint host. Connect with rediss:// because in-transit encryption is on."
  value       = aws_elasticache_replication_group.this.primary_endpoint_address
}

output "reader_endpoint_address" {
  description = "Reader endpoint host."
  value       = aws_elasticache_replication_group.this.reader_endpoint_address
}

output "port" {
  description = "Redis port."
  value       = aws_elasticache_replication_group.this.port
}

output "replication_group_id" {
  description = "Replication group ID."
  value       = aws_elasticache_replication_group.this.id
}

output "replication_group_arn" {
  description = "Replication group ARN."
  value       = aws_elasticache_replication_group.this.arn
}

output "persistence_mode" {
  description = "Persistence applied to the group: RDB snapshots with the retention in days, or none."
  value       = var.redis.snapshot_retention_limit > 0 ? "rdb-snapshots-${var.redis.snapshot_retention_limit}d" : "none"
}
