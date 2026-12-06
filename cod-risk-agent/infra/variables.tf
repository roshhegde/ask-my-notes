variable "project_name" {
  description = "Prefix used for every resource name."
  type        = string
  default     = "cod-risk-agent"
}

variable "region" {
  description = "AWS region. us-east-1 has the widest Bedrock model choice."
  type        = string
  default     = "us-east-1"
}

variable "alert_email" {
  description = "Email that receives budget alerts. You must confirm the AWS email."
  type        = string
}

variable "monthly_budget_usd" {
  description = "Monthly spend that triggers alerts."
  type        = string
  default     = "2"
}

variable "chat_model_id" {
  description = "Bedrock model that re-reads grey-zone addresses. Nova Micro is the cheapest."
  type        = string
  default     = "amazon.nova-micro-v1:0"
}

variable "api_token" {
  description = "Shared secret the checkout sends as the x-api-token header. Make up a long random string."
  type        = string
  sensitive   = true
}
