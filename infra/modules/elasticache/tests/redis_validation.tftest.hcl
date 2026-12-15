mock_provider "aws" {}

variables {
  project            = "awws"
  owner              = "platform"
  subnet_ids         = ["subnet-aaaa1111", "subnet-bbbb2222"]
  security_group_ids = ["sg-aaaa1111"]
}

run "prod_compliant_is_accepted" {
  command = plan

  variables {
    redis = {
      environment                = "prod"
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
  }

  assert {
    condition     = aws_elasticache_replication_group.this.multi_az_enabled
    error_message = "prod must plan a Multi-AZ replication group"
  }
}

run "prod_single_node_is_rejected" {
  command = plan

  variables {
    redis = {
      environment                = "prod"
      node_type                  = "cache.t4g.small"
      engine_version             = "7.1"
      parameter_group_name       = "default.redis7"
      num_cache_clusters         = 1
      multi_az_enabled           = false
      automatic_failover_enabled = false
      snapshot_retention_limit   = 7
      snapshot_window            = "02:00-03:00"
      maintenance_window         = "sun:05:00-sun:06:00"
    }
  }

  expect_failures = [var.redis]
}

run "dev_single_node_is_accepted" {
  command = plan

  variables {
    redis = {
      environment                = "dev"
      node_type                  = "cache.t4g.micro"
      engine_version             = "7.1"
      parameter_group_name       = "default.redis7"
      num_cache_clusters         = 1
      multi_az_enabled           = false
      automatic_failover_enabled = false
      snapshot_retention_limit   = 0
      snapshot_window            = "02:00-03:00"
      maintenance_window         = "sun:05:00-sun:06:00"
    }
  }

  assert {
    condition     = aws_elasticache_replication_group.this.num_cache_clusters == 1
    error_message = "dev must accept a single node"
  }
}

run "prod_two_nodes_without_failover_is_rejected" {
  command = plan

  variables {
    redis = {
      environment                = "prod"
      node_type                  = "cache.t4g.small"
      engine_version             = "7.1"
      parameter_group_name       = "default.redis7"
      num_cache_clusters         = 2
      multi_az_enabled           = false
      automatic_failover_enabled = false
      snapshot_retention_limit   = 7
      snapshot_window            = "02:00-03:00"
      maintenance_window         = "sun:05:00-sun:06:00"
    }
  }

  expect_failures = [var.redis]
}

run "prod_without_persistence_is_rejected" {
  command = plan

  variables {
    redis = {
      environment                = "prod"
      node_type                  = "cache.t4g.small"
      engine_version             = "7.1"
      parameter_group_name       = "default.redis7"
      num_cache_clusters         = 2
      multi_az_enabled           = true
      automatic_failover_enabled = true
      snapshot_retention_limit   = 0
      snapshot_window            = "02:00-03:00"
      maintenance_window         = "sun:05:00-sun:06:00"
    }
  }

  expect_failures = [var.redis]
}
