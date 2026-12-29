# The state backend is made once by bootstrap-state.sh, which also writes backend.hcl (not
# committed: it names your account). Then:
#
#   export AWS_PROFILE=<your profile>
#   scripts/build_lambda.sh
#   terraform -chdir=infra/terraform init -backend-config=backend.hcl
#   terraform -chdir=infra/terraform plan

terraform {
  required_version = ">= 1.11.0"

  # Partial configuration: bucket, key, region and lock table come from backend.hcl.
  backend "s3" {}

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
  }
}

provider "aws" {
  region = var.region

  # Refuses to run against any account but the one named in terraform.tfvars.
  allowed_account_ids = [var.account_id]

  default_tags {
    tags = var.tags
  }
}
