terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.60"
    }
  }
  # Configure a remote backend in production (S3 + DynamoDB lock):
  # backend "s3" {}
}

provider "aws" {
  region = var.region
}
