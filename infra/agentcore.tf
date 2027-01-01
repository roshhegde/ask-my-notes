# Step 5: Amazon Bedrock AgentCore.
#
# Four building blocks, all created here:
#   Memory   - stores each chat session's turns, so follow-up questions work.
#              The ask Lambda reads and writes it (real on Floci too).
#   Runtime  - hosts the agent in agent/ as a container, one microVM per
#              session. Floci only records it; invoking it returns a canned reply.
#   Gateway  - exposes the ask Lambda as an MCP tool ("ask_notes") that any
#              agent can discover and call. Floci only records the settings.
#   Identity - the Runtime gets a workload identity automatically.
#
# Cost guard: by default these exist only in the "local" (Floci) workspace.
# See var.enable_agentcore and docs/learning/agentcore.md.

locals {
  agentcore_on = coalesce(var.enable_agentcore, local.use_floci)
  # AgentCore names allow letters, digits and underscores only (no hyphens).
  agentcore_prefix = replace(var.project_name, "-", "_")
}

# ---------------------------------------------------------------- Memory ---

resource "aws_bedrockagentcore_memory" "chat" {
  count = local.agentcore_on ? 1 : 0

  name        = "${local.agentcore_prefix}_chat"
  description = "Short-term conversation history for ask-my-notes"
  # Governance: conversations are deleted automatically after this many days.
  event_expiry_duration = var.agentcore_memory_days
}

# Least privilege: the ask Lambda may only add and read events in this one memory.
resource "aws_iam_role_policy" "ask_memory" {
  count = local.agentcore_on ? 1 : 0

  name = "agentcore-memory"
  role = aws_iam_role.ask.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["bedrock-agentcore:CreateEvent", "bedrock-agentcore:ListEvents"]
      Resource = aws_bedrockagentcore_memory.chat[0].arn
    }]
  })
}

# ------------------------------------------------- Shared service role ---

# AgentCore (not Lambda) assumes this role to pull the agent image and to
# call the ask Lambda on the Gateway's behalf.
resource "aws_iam_role" "agentcore" {
  count = local.agentcore_on ? 1 : 0

  name = "${var.project_name}-agentcore"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "bedrock-agentcore.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "agentcore" {
  count = local.agentcore_on ? 1 : 0

  role = aws_iam_role.agentcore[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        # Runtime: pull the agent container image.
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
        Resource = "*"
      },
      {
        # Gateway: call only the ask Lambda.
        Effect   = "Allow"
        Action   = "lambda:InvokeFunction"
        Resource = aws_lambda_function.ask.arn
      },
      {
        # Runtime: the agent keeps its own conversation in the same memory.
        Effect   = "Allow"
        Action   = ["bedrock-agentcore:CreateEvent", "bedrock-agentcore:ListEvents"]
        Resource = aws_bedrockagentcore_memory.chat[0].arn
      },
    ]
  })
}

# --------------------------------------------------------------- Runtime ---

resource "aws_bedrockagentcore_agent_runtime" "agent" {
  count = local.agentcore_on ? 1 : 0

  agent_runtime_name = "${local.agentcore_prefix}_agent"
  description        = "Notes agent from agent/ (calls the ask_notes tool)"
  role_arn           = aws_iam_role.agentcore[0].arn

  agent_runtime_artifact {
    container_configuration {
      container_uri = var.agent_container_uri
    }
  }

  # PUBLIC = AgentCore's managed network. VPC mode is the production choice
  # when the agent must reach private resources.
  network_configuration {
    network_mode = "PUBLIC"
  }

  environment_variables = {
    ASK_URL   = local.use_floci ? "${local.floci_url}/execute-api/${aws_apigatewayv2_api.http.id}/$default/ask" : "${aws_apigatewayv2_api.http.api_endpoint}/ask"
    MEMORY_ID = aws_bedrockagentcore_memory.chat[0].id
  }

  depends_on = [aws_iam_role_policy.agentcore]
}

# --------------------------------------------------------------- Gateway ---

resource "aws_bedrockagentcore_gateway" "tools" {
  count = local.agentcore_on ? 1 : 0

  name     = "${var.project_name}-tools"
  role_arn = aws_iam_role.agentcore[0].arn

  # AWS_IAM: callers sign requests with AWS credentials (SigV4). No identity
  # provider to set up. CUSTOM_JWT (Cognito, Okta...) is for end users.
  authorizer_type = "AWS_IAM"
  protocol_type   = "MCP"
}

resource "aws_bedrockagentcore_gateway_target" "ask" {
  count = local.agentcore_on ? 1 : 0

  name               = "ask-notes"
  gateway_identifier = aws_bedrockagentcore_gateway.tools[0].gateway_id
  description        = "The existing ask Lambda, exposed as an MCP tool"

  # The Gateway calls the Lambda using its own IAM role (aws_iam_role.agentcore).
  # Floci doesn't store this block and Terraform then reports a false
  # "inconsistent result" error, so it is only sent to real AWS.
  dynamic "credential_provider_configuration" {
    for_each = local.use_floci ? [] : [1]
    content {
      gateway_iam_role {}
    }
  }

  target_configuration {
    mcp {
      lambda {
        lambda_arn = aws_lambda_function.ask.arn

        # This schema is what an agent sees when it lists the gateway's tools.
        tool_schema {
          inline_payload {
            name        = "ask_notes"
            description = "Answer a question using the user's uploaded notes."

            input_schema {
              type = "object"

              property {
                name        = "question"
                type        = "string"
                description = "The question to answer from the notes"
                required    = true
              }

              property {
                name        = "session_id"
                type        = "string"
                description = "Optional conversation id, so follow-ups have context"
              }
            }
          }
        }
      }
    }
  }
}
