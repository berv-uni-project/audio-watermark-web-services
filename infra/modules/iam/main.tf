data "aws_caller_identity" "current" {}
data "aws_region" "current" {}

locals {
  name       = "${var.project}-${var.environment}"
  account_id = data.aws_caller_identity.current.account_id
  region     = data.aws_region.current.name
  tags = merge(var.extra_tags, {
    Environment = var.environment
    project     = var.project
    owner       = var.owner
  })
}

data "aws_iam_policy_document" "assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

# ---- Execution role: pulls the image, writes logs, reads only its own secrets at launch.
data "aws_iam_policy_document" "execution" {
  for_each = var.services

  statement {
    sid       = "EcrAuth"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"] # The action does not support resource-level scoping.
  }
  statement {
    sid       = "EcrPull"
    actions   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
    resources = var.ecr_repository_arns
  }
  statement {
    sid     = "Logs"
    actions = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [
      "arn:aws:logs:${local.region}:${local.account_id}:log-group:${each.value.log_group_name}",
      "arn:aws:logs:${local.region}:${local.account_id}:log-group:${each.value.log_group_name}:*",
    ]
  }
  dynamic "statement" {
    for_each = length(each.value.secret_arns) > 0 ? [1] : []
    content {
      sid       = "OwnSecrets"
      actions   = ["secretsmanager:GetSecretValue"]
      resources = each.value.secret_arns
    }
  }
  dynamic "statement" {
    for_each = length(each.value.secret_arns) > 0 && var.kms_key_arn != null ? [1] : []
    content {
      sid       = "SecretsKey"
      actions   = ["kms:Decrypt"]
      resources = [var.kms_key_arn]
      condition {
        test     = "StringEquals"
        variable = "kms:ViaService"
        values   = ["secretsmanager.${local.region}.amazonaws.com"]
      }
    }
  }
}

resource "aws_iam_role" "execution" {
  for_each = var.services

  name               = "${local.name}-${each.key}-exec"
  assume_role_policy = data.aws_iam_policy_document.assume.json
  tags               = merge(local.tags, { Name = "${local.name}-${each.key}-exec" })
}

resource "aws_iam_role_policy" "execution" {
  for_each = var.services

  name   = "execution"
  role   = aws_iam_role.execution[each.key].id
  policy = data.aws_iam_policy_document.execution[each.key].json
}

# ---- Task role: what the running code may do. Own bucket prefixes and own Redis only.
# The database is reached over the network (security group) with the injected credentials,
# so the task role holds no database or secret permission.
data "aws_iam_policy_document" "task" {
  for_each = var.services

  dynamic "statement" {
    for_each = length(each.value.bucket_read_prefixes) > 0 ? [1] : []
    content {
      sid       = "ReadOwnPrefix"
      actions   = ["s3:GetObject"]
      resources = [for p in each.value.bucket_read_prefixes : "${var.bucket_arn}/${p}*"]
    }
  }
  dynamic "statement" {
    for_each = length(each.value.bucket_write_prefixes) > 0 ? [1] : []
    content {
      sid       = "WriteOwnPrefix"
      actions   = ["s3:PutObject", "s3:AbortMultipartUpload"]
      resources = [for p in each.value.bucket_write_prefixes : "${var.bucket_arn}/${p}*"]
    }
  }
  dynamic "statement" {
    for_each = length(each.value.bucket_delete_prefixes) > 0 ? [1] : []
    content {
      sid       = "DeleteOwnPrefix"
      actions   = ["s3:DeleteObject"]
      resources = [for p in each.value.bucket_delete_prefixes : "${var.bucket_arn}/${p}*"]
    }
  }
  dynamic "statement" {
    for_each = length(setunion(each.value.bucket_read_prefixes, each.value.bucket_write_prefixes, each.value.bucket_delete_prefixes)) > 0 ? [1] : []
    content {
      sid       = "ListOwnPrefix"
      actions   = ["s3:ListBucket"]
      resources = [var.bucket_arn]
      condition {
        test     = "StringLike"
        variable = "s3:prefix"
        values = [
          for p in setunion(each.value.bucket_read_prefixes, each.value.bucket_write_prefixes, each.value.bucket_delete_prefixes) : "${p}*"
        ]
      }
    }
  }
  dynamic "statement" {
    for_each = each.value.redis_access ? [1] : []
    content {
      sid       = "OwnRedis"
      actions   = ["elasticache:Connect"]
      resources = [var.redis_replication_group_arn]
    }
  }
}

# An IAM role policy needs at least one statement. A service with no grants gets an explicit deny.
data "aws_iam_policy_document" "task_final" {
  for_each = var.services

  source_policy_documents = [data.aws_iam_policy_document.task[each.key].json]

  statement {
    sid     = "DenyOutsideBucketPrefixes"
    effect  = "Deny"
    actions = ["s3:*"]
    not_resources = concat(
      [var.bucket_arn],
      [for p in setunion(each.value.bucket_read_prefixes, each.value.bucket_write_prefixes, each.value.bucket_delete_prefixes) : "${var.bucket_arn}/${p}*"],
    )
  }
}

resource "aws_iam_role" "task" {
  for_each = var.services

  name               = "${local.name}-${each.key}-task"
  assume_role_policy = data.aws_iam_policy_document.assume.json
  tags               = merge(local.tags, { Name = "${local.name}-${each.key}-task" })
}

resource "aws_iam_role_policy" "task" {
  for_each = var.services

  name   = "task"
  role   = aws_iam_role.task[each.key].id
  policy = data.aws_iam_policy_document.task_final[each.key].json
}
