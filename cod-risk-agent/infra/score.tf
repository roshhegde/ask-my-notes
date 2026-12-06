# POST /score -> Lambda scores one COD order. No database: the merchant sends the
# buyer's history with the order, and decisions go to CloudWatch Logs as the audit trail.

data "archive_file" "score" {
  type        = "zip"
  source_dir  = "${path.module}/../src"
  output_path = "${path.module}/../build/score.zip"
  excludes    = ["**/__pycache__/**"]
}

resource "aws_iam_role" "score" {
  name = "${var.project_name}-score"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

# Least privilege: one model, its own log group, nothing else.
resource "aws_iam_role_policy" "score" {
  role = aws_iam_role.score.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "bedrock:InvokeModel" # Converse uses this permission
        Resource = "arn:aws:bedrock:${var.region}::foundation-model/${var.chat_model_id}"
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.score.arn}:*"
      },
    ]
  })
}

resource "aws_cloudwatch_log_group" "score" {
  name              = "/aws/lambda/${var.project_name}-score"
  retention_in_days = 30 # audit trail; short retention keeps log storage near $0
}

resource "aws_lambda_function" "score" {
  function_name    = "${var.project_name}-score"
  role             = aws_iam_role.score.arn
  runtime          = "python3.12"
  architectures    = ["arm64"] # ~20% cheaper than x86
  handler          = "handler.handler"
  filename         = data.archive_file.score.output_path
  source_code_hash = data.archive_file.score.output_base64sha256
  memory_size      = 256
  timeout          = local.use_floci ? 60 : 10 # checkout can't wait long; a laptop model is slower

  # No reserved concurrency: new accounts can't reserve any (limit is 10).
  # The API throttle below is what caps request volume and Bedrock spend.

  environment {
    variables = {
      LLM_BACKEND   = "bedrock" # on Floci, Converse is forwarded to Ollama
      CHAT_MODEL_ID = var.chat_model_id
      API_TOKEN     = var.api_token
    }
  }

  depends_on = [aws_cloudwatch_log_group.score]
}

# HTTP API: ~70% cheaper than REST API, $1 per million requests.
resource "aws_apigatewayv2_api" "http" {
  name          = "${var.project_name}-api"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_integration" "score" {
  api_id                 = aws_apigatewayv2_api.http.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.score.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "score" {
  api_id    = aws_apigatewayv2_api.http.id
  route_key = "POST /score"
  target    = "integrations/${aws_apigatewayv2_integration.score.id}"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.http.id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_rate_limit  = 5
    throttling_burst_limit = 10
  }
}

resource "aws_lambda_permission" "api_invoke_score" {
  statement_id  = "AllowHttpApiInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.score.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.http.execution_arn}/*/*/score"
}
