# The TLS-only bucket policy rendered with the real provider (offline, no AWS call).
provider "aws" {
  region                      = "eu-west-1"
  access_key                  = "test"
  secret_key                  = "test"
  skip_credentials_validation = true
  skip_requesting_account_id  = true
  skip_metadata_api_check     = true
  skip_region_validation      = true
}

variables {
  environment        = "dev"
  project            = "awws"
  owner              = "platform"
  bucket_name        = "awws-dev-objects"
  lifecycle_prefixes = ["uploads/"]
  lifecycle_days     = 30
  force_destroy      = true
}

run "bucket_policy_denies_plain_http" {
  command = plan

  assert {
    condition = anytrue([
      for s in flatten([jsondecode(data.aws_iam_policy_document.tls_only.json).Statement]) :
      s.Effect == "Deny" && strcontains(jsonencode(s.Condition), "aws:SecureTransport") && strcontains(jsonencode(s.Condition), "false")
    ])
    error_message = "the bucket policy must deny requests without TLS"
  }
}
