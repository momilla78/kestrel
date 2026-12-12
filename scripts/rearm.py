"""Switch Kestrel back on after the circuit breaker or the monthly budget stopped it
(README, "Circuit breaker").

Only after understanding why it tripped: the alarm name and reason are in the Slack message
and in the log group /aws/lambda/kestrel-breaker; a budget stop is in the budget alerts. After a
budget stop, raise monthly_budget_usd or wait for the next month first.

  AWS_PROFILE=<your profile> .venv/bin/python scripts/rearm.py
"""
import os

import boto3

session = boto3.Session(region_name=os.environ.get("AWS_REGION", "eu-central-1"))
FUNCTION = SCHEDULE = ROLE = "kestrel-daily"
BUDGET_STOP = "kestrel-budget-stop"  # the deny-all policy the budget action attaches

iam = session.client("iam")
account = session.client("sts").get_caller_identity()["Account"]
try:
    iam.detach_role_policy(RoleName=ROLE, PolicyArn=f"arn:aws:iam::{account}:policy/{BUDGET_STOP}")
    print("budget stop policy detached")
except iam.exceptions.NoSuchEntityException:
    pass  # not attached: the budget did not trip

session.client("lambda").delete_function_concurrency(FunctionName=FUNCTION)
sched = session.client("scheduler")
cur = sched.get_schedule(Name=SCHEDULE)
sched.update_schedule(Name=SCHEDULE, ScheduleExpression=cur["ScheduleExpression"],
                      ScheduleExpressionTimezone=cur["ScheduleExpressionTimezone"],
                      FlexibleTimeWindow=cur["FlexibleTimeWindow"], Target=cur["Target"],
                      State="ENABLED")
cw = session.client("cloudwatch")
for alarm in cw.describe_alarms(AlarmNamePrefix="kestrel-too-many-")["MetricAlarms"]:
    if alarm["StateValue"] == "ALARM":
        cw.set_alarm_state(AlarmName=alarm["AlarmName"], StateValue="OK",
                           StateReason="Re-armed by hand (scripts/rearm.py)")

concurrency = session.client("lambda").get_function_concurrency(FunctionName=FUNCTION)
state = sched.get_schedule(Name=SCHEDULE)["State"]
print(f"daily function concurrency: {concurrency.get('ReservedConcurrentExecutions', 'unreserved')}; "
      f"schedule: {state}")
