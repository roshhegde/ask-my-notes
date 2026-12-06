output "score_url" {
  description = "POST an order here with the x-api-token header."
  value = local.use_floci ? (
    "${local.floci_url}/execute-api/${aws_apigatewayv2_api.http.id}/$default/score"
  ) : "${aws_apigatewayv2_stage.default.invoke_url}/score"
}
