output "data_bucket" {
  value = aws_s3_bucket.data.id
}

output "function" {
  value = aws_lambda_function.daily.function_name
}

output "budget_topic" {
  description = "SNS topic of the budget alerts: subscribe a chat integration or a mailbox to it"
  value       = aws_sns_topic.budget.arn
}
