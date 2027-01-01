output "notes_bucket" {
  description = "Upload your notes to s3://<this>/notes/"
  value       = aws_s3_bucket.notes.bucket
}

output "ask_url" {
  description = "POST {\"question\": \"...\"} here"
  # Floci serves HTTP APIs under localhost:4566/execute-api/<id>/<stage>/...
  value = local.use_floci ? "${local.floci_url}/execute-api/${aws_apigatewayv2_api.http.id}/$default/ask" : "${aws_apigatewayv2_api.http.api_endpoint}/ask"
}

output "agentcore_memory_id" {
  description = "AgentCore Memory that stores chat history (null when AgentCore is off)"
  value       = one(aws_bedrockagentcore_memory.chat[*].id)
}

output "agent_runtime_arn" {
  description = "Pass this to `aws bedrock-agentcore invoke-agent-runtime`"
  value       = one(aws_bedrockagentcore_agent_runtime.agent[*].agent_runtime_arn)
}

output "gateway_id" {
  description = "AgentCore Gateway that exposes ask_notes as an MCP tool"
  value       = one(aws_bedrockagentcore_gateway.tools[*].gateway_id)
}
