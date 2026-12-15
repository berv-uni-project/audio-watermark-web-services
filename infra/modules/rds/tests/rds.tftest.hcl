mock_provider "aws" {}

variables {
  project                = "awws"
  owner                  = "platform"
  subnet_ids             = ["subnet-aaaa1111", "subnet-bbbb2222"]
  security_group_ids     = ["sg-aaaa1111"]
  engine_version         = "17"
  parameter_group_family = "postgres17"
  instance_class         = "db.t4g.medium"
  allocated_storage      = 50
  max_allocated_storage  = 200
  db_name                = "watermark"
  master_username        = "watermark"
  multi_az               = true
}

run "prod_compliant_is_accepted" {
  command = plan

  variables {
    environment           = "prod"
    backup_retention_days = 7
    deletion_protection   = true
    skip_final_snapshot   = false
  }

  assert {
    condition = (
      aws_db_instance.this.storage_encrypted
      && aws_db_instance.this.deletion_protection
      && aws_db_instance.this.backup_retention_period >= 7
      && !aws_db_instance.this.publicly_accessible
    )
    error_message = "prod RDS must be encrypted, protected, backed up for 7+ days and private"
  }
}

run "prod_short_backup_is_rejected" {
  command = plan

  variables {
    environment           = "prod"
    backup_retention_days = 6
    deletion_protection   = true
    skip_final_snapshot   = false
  }

  expect_failures = [aws_db_instance.this]
}

run "prod_without_deletion_protection_is_rejected" {
  command = plan

  variables {
    environment           = "prod"
    backup_retention_days = 7
    deletion_protection   = false
    skip_final_snapshot   = false
  }

  expect_failures = [aws_db_instance.this]
}

run "dev_may_be_unprotected" {
  command = plan

  variables {
    environment           = "dev"
    multi_az              = false
    backup_retention_days = 1
    deletion_protection   = false
    skip_final_snapshot   = true
  }

  assert {
    condition     = aws_db_instance.this.storage_encrypted && !aws_db_instance.this.deletion_protection
    error_message = "dev stays encrypted but may be destroyed"
  }
}
