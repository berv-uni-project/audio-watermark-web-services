# Partial S3 backend configuration for staging (terraform init -backend-config=...).
# Create the bucket once with infra/bootstrap (see infra/README.md) and replace the bucket name.
# The state holds generated secret values, so encryption stays on (Req 10.5, 10.6).
bucket       = "REPLACE-with-the-state-bucket-name"
key          = "awws/staging/terraform.tfstate"
region       = "us-east-1"
encrypt      = true
use_lockfile = true