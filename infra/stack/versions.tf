terraform {
  # 1.10 adds S3-native state locking (use_lockfile). OpenTofu supports it from 1.10.
  required_version = ">= 1.10.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 5.40, < 7.0"
    }
    auth0 = {
      source  = "auth0/auth0"
      version = "~> 1.0"
    }
    random = {
      source  = "hashicorp/random"
      version = ">= 3.5, < 4.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = ">= 2.4"
    }
  }

  # Partial configuration. The bucket, key, region, encryption and locking come from
  # infra/envs/<env>/backend.hcl (terraform init -backend-config=...), because backend blocks
  # cannot read variables. The state holds generated secret values, so the backend must stay
  # encrypted (Req 10.5, 10.6).
  backend "s3" {}
}

provider "aws" {
  region = var.region
}

# Credentials come from the AUTH0_CLIENT_ID and AUTH0_CLIENT_SECRET environment variables of a
# machine-to-machine application with Management API access. Nothing secret is written here.
provider "auth0" {
  domain = var.auth0_domain
}
