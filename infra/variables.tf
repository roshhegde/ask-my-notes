variable "project_name" {
  description = "Prefix used for every resource name."
  type        = string
  default     = "ask-my-notes"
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

variable "embed_model_id" {
  description = "Bedrock embedding model. Enabled automatically on first use."
  type        = string
  default     = "amazon.titan-embed-text-v2:0"
}

variable "chat_model_id" {
  description = "Bedrock chat model. Nova Micro is the cheapest; Claude Haiku answers better."
  type        = string
  default     = "amazon.nova-micro-v1:0"
}

variable "ollama_embed_model" {
  description = "Ollama embedding model used in the local (Floci) workspace."
  type        = string
  default     = "nomic-embed-text"
}

variable "enable_agentcore" {
  description = <<-EOT
    Create the AgentCore resources (Memory, Runtime, Gateway). null means
    "only in the local Floci workspace", so nothing AgentCore lands on real
    AWS unless you set this to true on purpose.
  EOT
  type        = bool
  default     = null
}

variable "agentcore_memory_days" {
  description = "Days AgentCore Memory keeps each conversation event (7-365)."
  type        = number
  default     = 7
}

variable "agent_container_uri" {
  description = "Container image for the Agent Runtime. On real AWS this must be an arm64 image in ECR. Floci never pulls it."
  type        = string
  default     = "000000000000.dkr.ecr.us-east-1.amazonaws.com/ask-my-notes-agent:latest"
}
