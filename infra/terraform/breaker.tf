# Circuit breaker: if Kestrel starts running away, it is stopped automatically within minutes,
# without waiting for anyone to read Slack.
#
#   alarm (too many runs / too many model calls) -> EventBridge -> kestrel-breaker
#   -> daily function concurrency 0 + schedule disabled + Slack message
#
# Switching back on is manual only (README, "Circuit breaker"). NB: a `terraform apply` after a
# trip shows both as drift and would switch them back on: read the plan.

locals {
  breaker_name = "${local.name}-breaker"
  alarms = merge(
    {
      runs = {
        name        = "${local.name}-too-many-runs"
        description = "Kestrel ran more than 3 times in an hour (normal: once a day)"
        namespace   = "AWS/Lambda"
        metric      = "Invocations"
        dimensions  = { FunctionName = aws_lambda_function.daily.function_name }
        threshold   = 3
      }
    },
    var.model_profile == "" ? {} : {
      model_calls = {
        name        = "${local.name}-too-many-model-calls"
        description = "More than ${var.max_model_calls_per_hour} model calls in an hour (normal: at most 40 a day)"
        namespace   = "AWS/Bedrock"
        metric      = "Invocations"
        dimensions  = { ModelId = var.model_profile }
        threshold   = var.max_model_calls_per_hour
      }
    },
  )
}

# One datapoint is the sum over a whole hour. With 5-minute buckets and 1 of 12 datapoints
# breaching, the threshold was compared with each 5 minutes, not with the hour the alarms
# describe. CloudWatch evaluates an alarm with a period of a minute or more every minute, on a
# sliding window by default: this is a rolling hourly total, not one per clock hour.
resource "aws_cloudwatch_metric_alarm" "breaker" {
  for_each            = local.alarms
  alarm_name          = each.value.name
  alarm_description   = each.value.description
  namespace           = each.value.namespace
  metric_name         = each.value.metric
  dimensions          = each.value.dimensions
  statistic           = "Sum"
  period              = 3600
  evaluation_periods  = 1
  datapoints_to_alarm = 1
  threshold           = each.value.threshold
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
}

# --- the breaker function ------------------------------------------------------------------

resource "aws_iam_role" "breaker" {
  name               = local.breaker_name
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "breaker" {
  statement {
    sid       = "BlockDailyFunction"
    actions   = ["lambda:PutFunctionConcurrency"]
    resources = [aws_lambda_function.daily.arn]
  }

  statement {
    sid       = "DisableSchedule"
    actions   = ["scheduler:GetSchedule", "scheduler:UpdateSchedule"]
    resources = [aws_scheduler_schedule.daily.arn]
  }

  # UpdateSchedule re-sends the target, which passes the scheduler's role.
  statement {
    sid       = "PassSchedulerRole"
    actions   = ["iam:PassRole"]
    resources = [aws_iam_role.scheduler.arn]
  }

  statement {
    sid       = "ReadWebhook"
    actions   = ["ssm:GetParameter"]
    resources = ["arn:aws:ssm:${var.region}:${var.account_id}:parameter${var.webhook_parameter}"]
  }

  statement {
    sid       = "DecryptWebhookViaSsm"
    actions   = ["kms:Decrypt"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["ssm.${var.region}.amazonaws.com"]
    }
  }

  statement {
    sid       = "WriteOwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.breaker.arn}:*"]
  }
}

resource "aws_iam_role_policy" "breaker" {
  name   = "breaker"
  role   = aws_iam_role.breaker.id
  policy = data.aws_iam_policy_document.breaker.json
}

resource "aws_cloudwatch_log_group" "breaker" {
  name              = "/aws/lambda/${local.breaker_name}"
  retention_in_days = 90
}

resource "aws_lambda_function" "breaker" {
  function_name    = local.breaker_name
  role             = aws_iam_role.breaker.arn
  runtime          = "python3.11"
  architectures    = ["arm64"]
  handler          = "kestrel.breaker.lambda_handler"
  filename         = data.archive_file.lambda.output_path
  source_code_hash = data.archive_file.lambda.output_base64sha256
  timeout          = 60
  memory_size      = 128

  environment {
    variables = {
      DAILY_FUNCTION    = aws_lambda_function.daily.function_name
      DAILY_SCHEDULE    = aws_scheduler_schedule.daily.name
      WEBHOOK_PARAMETER = var.webhook_parameter
    }
  }

  depends_on = [aws_cloudwatch_log_group.breaker, aws_iam_role_policy.breaker]
}

# --- alarm -> breaker ------------------------------------------------------------------------

resource "aws_cloudwatch_event_rule" "breaker" {
  name        = local.breaker_name
  description = "A Kestrel runaway alarm went to ALARM"
  event_pattern = jsonencode({
    source        = ["aws.cloudwatch"]
    "detail-type" = ["CloudWatch Alarm State Change"]
    resources     = [for a in aws_cloudwatch_metric_alarm.breaker : a.arn]
    detail        = { state = { value = ["ALARM"] } }
  })
}

resource "aws_cloudwatch_event_target" "breaker" {
  rule = aws_cloudwatch_event_rule.breaker.name
  arn  = aws_lambda_function.breaker.arn
}

resource "aws_lambda_permission" "breaker" {
  statement_id  = "FromAlarmRule"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.breaker.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.breaker.arn
}
