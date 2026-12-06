terraform {
  required_version = ">= 1.6"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.4"
    }
  }
  # Local state on purpose, separate from ask-my-notes' state: this folder is its own stack.
}

# `terraform workspace select local` points everything at Floci (free AWS
# emulator on your Mac); Floci forwards Bedrock Converse calls to Ollama.
# The default workspace is real AWS.
locals {
  use_floci = terraform.workspace == "local"
  floci_url = "http://localhost:4566"
}

provider "aws" {
  region = var.region

  access_key                  = local.use_floci ? "test" : null
  secret_key                  = local.use_floci ? "test" : null
  skip_credentials_validation = local.use_floci
  skip_requesting_account_id  = local.use_floci
  skip_metadata_api_check     = local.use_floci

  dynamic "endpoints" {
    for_each = local.use_floci ? [1] : []
    content {
      apigatewayv2 = local.floci_url
      budgets      = local.floci_url
      iam          = local.floci_url
      lambda       = local.floci_url
      logs         = local.floci_url
      sts          = local.floci_url
    }
  }

  default_tags {
    tags = {
      Project = var.project_name
      Owner   = "roshhegde"
    }
  }
}
