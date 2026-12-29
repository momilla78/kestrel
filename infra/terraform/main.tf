# One private bucket, one Lambda, one schedule, and the model it may call.

locals {
  name   = "kestrel"
  bucket = "kestrel-data-${var.account_id}"
  # An inference profile id starts with a geography (eu., us., apac., global.): Bedrock then
  # authorises the profile and the foundation model in every Region the profile routes to.
  model_is_profile = can(regex("^(eu|us|apac|global)\\.", var.model_profile))
}

# --- state and archive -----------------------------------------------------------

resource "aws_s3_bucket" "data" {
  bucket = local.bucket
}

resource "aws_s3_bucket_public_access_block" "data" {
  bucket                  = aws_s3_bucket.data.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "data" {
  bucket = aws_s3_bucket.data.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "data" {
  bucket = aws_s3_bucket.data.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Versioning keeps yesterday's seen.json if a bad run overwrites it; old versions go after 30 days.
resource "aws_s3_bucket_versioning" "data" {
  bucket = aws_s3_bucket.data.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "data" {
  bucket = aws_s3_bucket.data.id
  rule {
    id     = "expire-old-versions"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 30
    }
    # An upload interrupted halfway leaves invisible parts that are billed until removed.
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
  depends_on = [aws_s3_bucket_versioning.data]
}

data "aws_iam_policy_document" "data_tls_only" {
  statement {
    sid       = "DenyInsecureTransport"
    effect    = "Deny"
    actions   = ["s3:*"]
    resources = [aws_s3_bucket.data.arn, "${aws_s3_bucket.data.arn}/*"]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
    condition {
      test     = "Bool"
      variable = "aws:SecureTransport"
      values   = ["false"]
    }
  }
}

resource "aws_s3_bucket_policy" "data" {
  bucket     = aws_s3_bucket.data.id
  policy     = data.aws_iam_policy_document.data_tls_only.json
  depends_on = [aws_s3_bucket_public_access_block.data]
}

# --- the daily function --------------------------------------------------------------

data "archive_file" "lambda" {
  type        = "zip"
  source_dir  = "${path.module}/../../build/lambda"
  output_path = "${path.module}/.terraform/lambda.zip"
}

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda" {
  name               = "${local.name}-daily"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

data "aws_iam_policy_document" "lambda" {
  statement {
    sid       = "ReadStateAndArchive"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.data.arn}/*"]
  }

  # Only the keys the daily run writes (src/kestrel/daily.py; tests/test_daily.py checks every
  # key it writes against this list). A bug or a hostile posting cannot overwrite anything else.
  statement {
    sid     = "WriteState"
    actions = ["s3:PutObject"]
    resources = [for key in [
      "seen.json",
      "sources.json",
      "meta.json",
      "offers/*.json",
      "presence/*.json",
      "runs/*.json",
    ] : "${aws_s3_bucket.data.arn}/${key}"]
  }

  # criteria.md on the bucket replaces the packaged criteria (handler.py): the function reads it
  # and must never be able to change what it is judged by, even if the list above grows.
  statement {
    sid       = "NeverWriteCriteria"
    effect    = "Deny"
    actions   = ["s3:PutObject", "s3:DeleteObject"]
    resources = ["${aws_s3_bucket.data.arn}/criteria.md"]
  }

  # Without ListBucket a missing key answers AccessDenied instead of NoSuchKey.
  statement {
    sid       = "ListForMissingKeys"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.data.arn]
  }

  statement {
    sid       = "ReadWebhook"
    actions   = ["ssm:GetParameter"]
    resources = ["arn:aws:ssm:${var.region}:${var.account_id}:parameter${var.webhook_parameter}"]
  }

  # The SecureString uses the AWS managed key aws/ssm; decrypt only through SSM.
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

  dynamic "statement" {
    for_each = var.model_profile == "" ? [] : [var.model_profile]
    content {
      sid     = "InvokeAssessmentModel"
      actions = ["bedrock:InvokeModel"]
      # Inference profile: the profile plus the model in each destination Region.
      # Plain model id: the foundation model in this Region only, no routing.
      resources = local.model_is_profile ? [
        "arn:aws:bedrock:${var.region}:${var.account_id}:inference-profile/${statement.value}",
        "arn:aws:bedrock:*::foundation-model/${regex("^[a-z]+\\.(.*)$", statement.value)[0]}",
      ] : ["arn:aws:bedrock:${var.region}::foundation-model/${statement.value}"]
    }
  }

  statement {
    sid       = "WriteOwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.lambda.arn}:*"]
  }
}

resource "aws_iam_role_policy" "lambda" {
  name   = "daily-run"
  role   = aws_iam_role.lambda.id
  policy = data.aws_iam_policy_document.lambda.json
}

resource "aws_cloudwatch_log_group" "lambda" {
  name              = "/aws/lambda/${local.name}-daily"
  retention_in_days = 30
}

# No reserved_concurrent_executions here, on purpose. Reserving even 1 would cap parallel runs,
# but AWS refuses any reservation that leaves the account under 10 unreserved executions, and a
# new account's limit can be exactly 10: the apply would fail. Runs are bounded instead by the
# schedule (once a day), Lambda's single retry, runs/<date>.json (a repeated run is a
# no-op) and the circuit breaker, which sets concurrency to 0 when there are too many runs.
resource "aws_lambda_function" "daily" {
  function_name    = "${local.name}-daily"
  role             = aws_iam_role.lambda.arn
  runtime          = "python3.11"
  architectures    = ["arm64"]
  handler          = "kestrel.handler.lambda_handler"
  filename         = data.archive_file.lambda.output_path
  source_code_hash = data.archive_file.lambda.output_base64sha256
  timeout          = 900  # boards at 2 s per host, then up to 40 model calls
  memory_size      = 1024 # roomy: a run reading ~6,000 postings uses about a quarter of it

  environment {
    variables = {
      BUCKET            = aws_s3_bucket.data.id
      WEBHOOK_PARAMETER = var.webhook_parameter
      KESTREL_MODEL     = var.model_profile
      KESTREL_PAGE_URL  = var.page_url
    }
  }

  depends_on = [aws_cloudwatch_log_group.lambda, aws_iam_role_policy.lambda]
}

# The scheduler invokes the function asynchronously: its own retry covers only the delivery of the
# event, never an error inside the function. One Lambda retry covers a crash or a timeout;
# runs/<date>.json makes a repeated run a no-op.
resource "aws_lambda_function_event_invoke_config" "daily" {
  function_name          = aws_lambda_function.daily.function_name
  maximum_retry_attempts = 1
}

# --- schedule ------------------------------------------------------------------------------

data "aws_iam_policy_document" "scheduler_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["scheduler.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [var.account_id]
    }
  }
}

resource "aws_iam_role" "scheduler" {
  name               = "${local.name}-scheduler"
  assume_role_policy = data.aws_iam_policy_document.scheduler_assume.json
}

data "aws_iam_policy_document" "scheduler" {
  statement {
    actions   = ["lambda:InvokeFunction"]
    resources = [aws_lambda_function.daily.arn]
  }
}

resource "aws_iam_role_policy" "scheduler" {
  name   = "invoke-daily"
  role   = aws_iam_role.scheduler.id
  policy = data.aws_iam_policy_document.scheduler.json
}

resource "aws_scheduler_schedule" "daily" {
  name                         = "${local.name}-daily"
  schedule_expression          = var.schedule
  schedule_expression_timezone = var.schedule_timezone

  flexible_time_window {
    mode = "OFF"
  }

  target {
    arn      = aws_lambda_function.daily.arn
    role_arn = aws_iam_role.scheduler.arn

    retry_policy {
      maximum_retry_attempts       = 1
      maximum_event_age_in_seconds = 3600
    }
  }
}
