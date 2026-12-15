locals {
  name    = "${var.project}-${var.environment}"
  is_prod = var.environment == "prod"
  tags = merge(var.extra_tags, {
    Environment = var.environment
    project     = var.project
    owner       = var.owner
  })
  all_names = setunion(var.generated_secrets, var.external_secrets)
}

resource "aws_secretsmanager_secret" "this" {
  for_each = local.all_names

  name                    = "${var.project}/${var.environment}/${each.key}"
  description             = "${each.key} for ${local.name}"
  kms_key_id              = var.kms_key_arn
  recovery_window_in_days = var.recovery_window_days

  tags = merge(local.tags, { Name = "${local.name}-${each.key}" })

  lifecycle {
    precondition {
      condition     = !local.is_prod || var.recovery_window_days >= 7
      error_message = "recovery_window_days must be at least 7 when environment is prod."
    }
    precondition {
      condition     = length(setintersection(var.generated_secrets, var.external_secrets)) == 0
      error_message = "A secret name cannot be in both generated_secrets and external_secrets."
    }
  }
}

resource "random_password" "generated" {
  for_each = var.generated_secrets

  length  = var.generated_length
  special = false
}

resource "aws_secretsmanager_secret_version" "generated" {
  for_each = var.generated_secrets

  secret_id     = aws_secretsmanager_secret.this[each.key].id
  secret_string = random_password.generated[each.key].result
}
