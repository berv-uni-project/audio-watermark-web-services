mock_provider "aws" {}

variables {
  environment      = "prod"
  project          = "awws"
  owner            = "platform"
  repository_names = ["api", "worker"]
  max_image_count  = 30
  force_delete     = false
}

run "repositories_are_immutable_scanned_and_expire_old_images" {
  command = plan

  assert {
    condition = alltrue([
      for r in aws_ecr_repository.this :
      r.image_tag_mutability == "IMMUTABLE" && r.image_scanning_configuration[0].scan_on_push && !r.force_delete
    ])
    error_message = "repositories must be immutable, scan on push and refuse force delete"
  }

  assert {
    condition = alltrue([
      for p in aws_ecr_lifecycle_policy.this :
      jsondecode(p.policy).rules[1].selection.countNumber == 30
    ])
    error_message = "the lifecycle policy must keep max_image_count images"
  }

  assert {
    condition     = length(aws_ecr_repository.this) == 2
    error_message = "one repository per name"
  }
}

run "bad_repository_name_is_rejected" {
  command = plan

  variables {
    repository_names = ["Api"]
  }

  expect_failures = [var.repository_names]
}
