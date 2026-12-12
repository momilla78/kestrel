# Monthly hard limit (README, "Circuit breaker"; ADR 0005). The breaker stops a runaway in
# minutes; this budget caps the month. It watches the account's actual spend, so it assumes an
# account dedicated to Kestrel, and it acts with hours of delay because cost data arrives late.

resource "aws_sns_topic" "budget" {
  name = "${local.name}-budget"
}

data "aws_iam_policy_document" "budget_topic" {
  statement {
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.budget.arn]
    principals {
      type        = "Service"
      identifiers = ["budgets.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }
}

resource "aws_sns_topic_policy" "budget" {
  arn    = aws_sns_topic.budget.arn
  policy = data.aws_iam_policy_document.budget_topic.json
}

resource "aws_budgets_budget" "monthly" {
  name         = "${local.name}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = [80, 100]
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_sns_topic_arns  = [aws_sns_topic.budget.arn]
      subscriber_email_addresses = var.budget_alert_emails
    }
  }

  depends_on = [aws_sns_topic_policy.budget]
}

# What the budget action attaches: deny everything to the daily function's role.
data "aws_iam_policy_document" "budget_stop" {
  statement {
    effect    = "Deny"
    actions   = ["*"]
    resources = ["*"]
  }
}

resource "aws_iam_policy" "budget_stop" {
  name        = "${local.name}-budget-stop"
  description = "Attached by the monthly budget action to stop the daily function; scripts/rearm.py detaches it"
  policy      = data.aws_iam_policy_document.budget_stop.json
}

# The role AWS Budgets assumes to run the action: attach and detach that one policy on that one
# role, nothing else.
data "aws_iam_policy_document" "budget_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["budgets.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }
}

resource "aws_iam_role" "budget_action" {
  name               = "${local.name}-budget-action"
  assume_role_policy = data.aws_iam_policy_document.budget_assume.json
}

data "aws_iam_policy_document" "budget_action" {
  statement {
    actions   = ["iam:AttachRolePolicy", "iam:DetachRolePolicy"]
    resources = [aws_iam_role.lambda.arn]
    condition {
      test     = "ArnEquals"
      variable = "iam:PolicyARN"
      values   = [aws_iam_policy.budget_stop.arn]
    }
  }
}

resource "aws_iam_role_policy" "budget_action" {
  name   = "attach-budget-stop"
  role   = aws_iam_role.budget_action.id
  policy = data.aws_iam_policy_document.budget_action.json
}

resource "aws_budgets_budget_action" "stop_daily" {
  budget_name        = aws_budgets_budget.monthly.name
  action_type        = "APPLY_IAM_POLICY"
  approval_model     = "AUTOMATIC"
  notification_type  = "ACTUAL"
  execution_role_arn = aws_iam_role.budget_action.arn

  action_threshold {
    action_threshold_type  = "PERCENTAGE"
    action_threshold_value = 100
  }

  definition {
    iam_action_definition {
      policy_arn = aws_iam_policy.budget_stop.arn
      roles      = [aws_iam_role.lambda.name]
    }
  }

  subscriber {
    address           = aws_sns_topic.budget.arn
    subscription_type = "SNS"
  }

  depends_on = [aws_iam_role_policy.budget_action]
}
