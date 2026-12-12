"""Circuit breaker: stops Kestrel when a CloudWatch alarm says something is running away.

Started by EventBridge on an alarm going to ALARM (Terraform: infra/terraform/breaker.tf).
It does three things, each independently, and reports what worked:
  1. reserved concurrency 0 on the daily function: it cannot run at all, whoever invokes it;
  2. the daily schedule disabled;
  3. a Slack message saying why and how to switch back on.
Switching back on is manual only (README, "Circuit breaker").
"""
import os

import boto3

from .notify import NotifyError, escape, post


def stop(function: str, schedule: str) -> list[str]:
    done = []
    try:
        boto3.client("lambda").put_function_concurrency(
            FunctionName=function, ReservedConcurrentExecutions=0)
        done.append("runs blocked (concurrency 0)")
    except Exception as e:  # keep going: the other measures still matter
        done.append(f"blocking runs FAILED: {type(e).__name__}")

    try:
        sched = boto3.client("scheduler")
        cur = sched.get_schedule(Name=schedule)
        sched.update_schedule(
            Name=schedule,
            ScheduleExpression=cur["ScheduleExpression"],
            ScheduleExpressionTimezone=cur.get("ScheduleExpressionTimezone", "UTC"),
            FlexibleTimeWindow=cur["FlexibleTimeWindow"],
            Target=cur["Target"],
            State="DISABLED",
        )
        done.append("schedule disabled")
    except Exception as e:
        done.append(f"disabling the schedule FAILED: {type(e).__name__}")
    return done


def lambda_handler(event, context):
    detail = event.get("detail", {})
    alarm = detail.get("alarmName", "?")
    if detail.get("state", {}).get("value") != "ALARM":
        return {"ignored": alarm}

    done = stop(os.environ["DAILY_FUNCTION"], os.environ["DAILY_SCHEDULE"])
    reason = detail.get("state", {}).get("reason", "")
    text = (f"🛑 *Kestrel stopped automatically* — alarm `{escape(alarm)}`\n"
            f"{escape(reason[:300])}\n"
            f"Done: {', '.join(done)}.\n"
            "Switching back on is manual only: see the README, section Circuit breaker.")
    print(text)
    try:
        webhook = boto3.client("ssm").get_parameter(
            Name=os.environ["WEBHOOK_PARAMETER"], WithDecryption=True)["Parameter"]["Value"]
        post(webhook, text)
    except (NotifyError, Exception) as e:
        # The stop already happened; the failed message must still be visible: Lambda errors.
        raise RuntimeError(f"breaker tripped ({', '.join(done)}) but Slack failed: {type(e).__name__}") from None
    return {"tripped": alarm, "done": done}
