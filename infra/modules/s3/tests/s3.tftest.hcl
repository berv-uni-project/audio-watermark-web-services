# Lifecycle and bucket policy checks. They replace a local test: the Local_Emulator does not
# demonstrably expire objects (Requirement 18.24), so retention is proven on the plan here.
mock_provider "aws" {
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}" }
  }
}

variables {
  environment          = "prod"
  project              = "awws"
  owner                = "platform"
  bucket_name          = "awws-prod-objects"
  lifecycle_prefixes   = ["uploads/", "results/"]
  lifecycle_days       = 30
  abort_multipart_days = 1
  force_destroy        = false
}

run "every_prefix_expires_after_the_retention_period" {
  command = plan

  assert {
    condition = toset([
      for r in aws_s3_bucket_lifecycle_configuration.this.rule : r.id if r.id != "abort-incomplete-multipart"
    ]) == toset(["expire-uploads", "expire-results"])
    error_message = "each lifecycle prefix needs its own expiration rule"
  }

  assert {
    condition = alltrue([
      for r in aws_s3_bucket_lifecycle_configuration.this.rule :
      r.status == "Enabled" && r.expiration[0].days == 30 if r.id != "abort-incomplete-multipart"
    ])
    error_message = "expiration rules must be Enabled and use lifecycle_days (30)"
  }

  assert {
    condition = toset([
      for r in aws_s3_bucket_lifecycle_configuration.this.rule : r.filter[0].prefix if r.id != "abort-incomplete-multipart"
    ]) == toset(["uploads/", "results/"])
    error_message = "expiration rules must filter on the configured prefixes"
  }

  assert {
    condition = anytrue([
      for r in aws_s3_bucket_lifecycle_configuration.this.rule :
      r.id == "abort-incomplete-multipart" && r.status == "Enabled" && r.abort_incomplete_multipart_upload[0].days_after_initiation == 1
    ])
    error_message = "incomplete multipart uploads must be aborted"
  }
}

run "retention_follows_the_variable" {
  command = plan

  variables {
    lifecycle_days = 7
  }

  assert {
    condition = alltrue([
      for r in aws_s3_bucket_lifecycle_configuration.this.rule :
      r.expiration[0].days == 7 if r.id != "abort-incomplete-multipart"
    ])
    error_message = "expiration days must follow lifecycle_days"
  }
}

run "bucket_is_private_and_encrypted" {
  command = plan

  assert {
    condition = (
      aws_s3_bucket_public_access_block.this.block_public_acls
      && aws_s3_bucket_public_access_block.this.block_public_policy
      && aws_s3_bucket_public_access_block.this.ignore_public_acls
      && aws_s3_bucket_public_access_block.this.restrict_public_buckets
    )
    error_message = "all four public access blocks must be on"
  }

  assert {
    condition     = one(aws_s3_bucket_server_side_encryption_configuration.this.rule).apply_server_side_encryption_by_default[0].sse_algorithm == "AES256"
    error_message = "default encryption must be on"
  }

  assert {
    condition     = aws_s3_bucket.this.force_destroy == false
    error_message = "prod bucket must not be force-destroyed"
  }
}

run "prefix_without_trailing_slash_is_rejected" {
  command = plan

  variables {
    lifecycle_prefixes = ["uploads"]
  }

  expect_failures = [var.lifecycle_prefixes]
}

run "zero_retention_is_rejected" {
  command = plan

  variables {
    lifecycle_days = 0
  }

  expect_failures = [var.lifecycle_days]
}
