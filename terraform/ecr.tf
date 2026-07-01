resource "aws_ecr_repository" "farmers_api" {
  name = var.project_name

  image_tag_mutability = "MUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  tags = {
    Name        = var.project_name
    Environment = "dev"
    ManagedBy   = "Terraform"
  }
}