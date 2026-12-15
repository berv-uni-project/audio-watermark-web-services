data "aws_region" "current" {}

locals {
  name        = "${var.project}-${var.environment}"
  full_name   = "${local.name}-${var.service_name}"
  create_cl   = var.create_cluster == null ? var.cluster_arn == null : var.create_cluster
  cluster_arn = local.create_cl ? aws_ecs_cluster.this[0].arn : var.cluster_arn
  log_group   = "/ecs/${local.full_name}"
  has_lb      = var.target_group_arn != null
  tags = merge(var.extra_tags, {
    Environment = var.environment
    project     = var.project
    owner       = var.owner
  })

  container = merge(
    {
      name                   = var.service_name
      image                  = var.image
      essential              = true
      environment            = [for k, v in var.environment_variables : { name = k, value = v }]
      secrets                = [for k, v in var.secret_variables : { name = k, valueFrom = v }]
      stopTimeout            = var.stop_timeout_seconds
      readonlyRootFilesystem = var.read_only_root_filesystem
      linuxParameters        = { initProcessEnabled = true }
      mountPoints            = var.read_only_root_filesystem ? [{ sourceVolume = "tmp", containerPath = "/tmp", readOnly = false }] : []
      logConfiguration = {
        logDriver = "awslogs"
        options = {
          awslogs-group         = local.log_group
          awslogs-region        = data.aws_region.current.name
          awslogs-stream-prefix = var.service_name
        }
      }
    },
    var.command == null ? {} : { command = var.command },
    var.container_port == null ? {} : { portMappings = [{ containerPort = var.container_port, protocol = "tcp" }] },
    var.container_health_check_command == null ? {} : {
      healthCheck = { command = var.container_health_check_command, interval = 15, timeout = 5, retries = 3, startPeriod = 30 }
    },
  )
}

resource "aws_ecs_cluster" "this" {
  count = local.create_cl ? 1 : 0

  name = local.name

  setting {
    name  = "containerInsights"
    value = var.container_insights ? "enabled" : "disabled"
  }

  tags = merge(local.tags, { Name = local.name })
}

resource "aws_cloudwatch_log_group" "this" {
  name              = local.log_group
  retention_in_days = var.log_retention_days
  kms_key_id        = var.log_kms_key_arn

  tags = merge(local.tags, { Name = local.log_group })
}

resource "aws_ecs_task_definition" "this" {
  family                   = local.full_name
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.cpu
  memory                   = var.memory
  execution_role_arn       = var.execution_role_arn
  task_role_arn            = var.task_role_arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = var.cpu_architecture
  }

  ephemeral_storage {
    size_in_gib = var.ephemeral_storage_gib
  }

  dynamic "volume" {
    for_each = var.read_only_root_filesystem ? [1] : []
    content {
      name = "tmp"
    }
  }

  container_definitions = jsonencode([local.container])

  tags = merge(local.tags, { Name = local.full_name })

  lifecycle {
    precondition {
      condition     = var.target_group_arn == null || var.container_port != null
      error_message = "container_port is required when target_group_arn is set."
    }
  }
}

resource "aws_ecs_service" "this" {
  name            = local.full_name
  cluster         = local.cluster_arn
  task_definition = aws_ecs_task_definition.this.arn
  desired_count   = var.desired_count
  launch_type     = "FARGATE"

  platform_version                   = "1.4.0"
  enable_execute_command             = false
  propagate_tags                     = "SERVICE"
  health_check_grace_period_seconds  = local.has_lb ? var.health_check_grace_seconds : null
  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200

  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }

  network_configuration {
    subnets          = var.subnet_ids
    security_groups  = var.security_group_ids
    assign_public_ip = false
  }

  dynamic "load_balancer" {
    for_each = local.has_lb ? [1] : []
    content {
      target_group_arn = var.target_group_arn
      container_name   = var.service_name
      container_port   = var.container_port
    }
  }

  tags = merge(local.tags, { Name = local.full_name })

  # Application Auto Scaling changes desired_count at runtime.
  lifecycle {
    ignore_changes = [desired_count]
  }

  depends_on = [aws_cloudwatch_log_group.this, terraform_data.listener_dependency]
}

# Listener ARNs are only a dependency hint so targets register after the listener exists.
resource "terraform_data" "listener_dependency" {
  input = var.listener_arns
}

