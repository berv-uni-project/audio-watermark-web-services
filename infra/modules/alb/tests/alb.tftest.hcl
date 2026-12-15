mock_provider "aws" {}

variables {
  project             = "awws"
  owner               = "platform"
  vpc_id              = "vpc-aaaa1111"
  subnet_ids          = ["subnet-aaaa1111", "subnet-bbbb2222"]
  security_group_ids  = ["sg-aaaa1111"]
  deletion_protection = false
}

run "dev_without_certificate_serves_http" {
  command = plan
  variables {
    environment = "dev"
  }
  assert {
    condition     = length(aws_lb_listener.https) == 0
    error_message = "dev without a certificate must not plan an HTTPS listener"
  }
}

run "prod_requires_certificate" {
  command = plan
  variables {
    environment         = "prod"
    deletion_protection = true
  }
  expect_failures = [aws_lb.this]
}

run "prod_requires_deletion_protection" {
  command = plan
  variables {
    environment     = "prod"
    certificate_arn = "arn:aws:acm:eu-west-1:123456789012:certificate/abc"
  }
  expect_failures = [aws_lb.this]
}
