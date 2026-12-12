variable "account_id" {
  description = "The AWS account Kestrel deploys to: a dedicated one is recommended"
  type        = string

  validation {
    condition     = can(regex("^[0-9]{12}$", var.account_id))
    error_message = "Must be a 12-digit AWS account id."
  }
}

variable "region" {
  description = "Region for every resource, Bedrock calls included"
  type        = string
  default     = "eu-central-1"
}

variable "tags" {
  description = "Tags on every resource, for cost allocation"
  type        = map(string)
  default = {
    Project   = "kestrel"
    ManagedBy = "terraform"
  }
}

variable "webhook_parameter" {
  description = "SSM SecureString holding the Slack Incoming Webhook URL, put there by hand (never in Terraform: it would sit in the state in clear)"
  type        = string
  default     = "/kestrel/slack-webhook"
}

variable "schedule" {
  description = "When the daily run starts, in schedule_timezone"
  type        = string
  default     = "cron(0 8 * * ? *)"
}

variable "schedule_timezone" {
  description = "Time zone of the schedule"
  type        = string
  default     = "Europe/Amsterdam"
}

variable "model_profile" {
  description = "Bedrock model id or inference profile id for the assessment, your choice (examples: eu.anthropic.claude-haiku-4-5-20251001-v1:0, openai.gpt-oss-120b-1:0), or empty to switch the assessment off"
  type        = string
}

variable "page_url" {
  description = "Optional link to the consultation page, added to the Slack recap"
  type        = string
  default     = ""
}

variable "max_model_calls_per_hour" {
  description = "Circuit breaker: more Bedrock calls than this in an hour stops the daily run (normal: a few dozen a day)"
  type        = number
  default     = 60
}

variable "monthly_budget_usd" {
  description = "Hard monthly limit on the account's actual spend, in USD: alerts at 80% and 100%, and at 100% the daily function's role gets a deny-all policy (hours of delay: cost data arrives late)"
  type        = number
  default     = 20

  validation {
    condition     = var.monthly_budget_usd > 0
    error_message = "monthly_budget_usd must be a positive amount."
  }
}

variable "budget_alert_emails" {
  description = "Optional e-mail addresses for the budget alerts (each confirms an AWS subscription e-mail)"
  type        = list(string)
  default     = []
}
