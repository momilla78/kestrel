"""Circuit breaker tests: AWS clients and Slack are mocked."""
import os
import unittest
from unittest import mock

from kestrel import breaker

ENV = {"DAILY_FUNCTION": "kestrel-daily", "DAILY_SCHEDULE": "kestrel-daily",
       "WEBHOOK_PARAMETER": "/kestrel/slack-webhook"}
ALARM = {"detail": {"alarmName": "kestrel-too-many-runs",
                    "state": {"value": "ALARM", "reason": "Threshold crossed: 7 > 3"}}}


class FakeAws:
    def __init__(self, fail=()):
        self.calls, self.fail = [], set(fail)

    def __call__(self, service):
        fake = mock.MagicMock()
        def record(name):
            def f(**kw):
                if name in self.fail:
                    raise RuntimeError(name)
                self.calls.append((name, kw))
                if name == "get_schedule":
                    return {"ScheduleExpression": "cron(0 8 * * ? *)", "ScheduleExpressionTimezone": "Europe/Amsterdam",
                            "FlexibleTimeWindow": {"Mode": "OFF"}, "Target": {"Arn": "a", "RoleArn": "r"}}
                if name == "get_parameter":
                    return {"Parameter": {"Value": "https://hooks.slack.com/services/T/B/X"}}
            return f
        for n in ("put_function_concurrency", "get_schedule", "update_schedule", "get_parameter"):
            setattr(fake, n, record(n))
        return fake


@mock.patch.dict(os.environ, ENV)
class Breaker(unittest.TestCase):
    def run_breaker(self, event=ALARM, fail=()):
        aws, sent = FakeAws(fail), []
        with mock.patch.object(breaker.boto3, "client", aws), \
             mock.patch.object(breaker, "post", lambda hook, text: sent.append(text)):
            result = breaker.lambda_handler(event, None)
        return aws.calls, sent, result

    def test_trip_blocks_function_disables_schedule_and_says_so(self):
        calls, sent, _ = self.run_breaker()
        self.assertIn(("put_function_concurrency",
                       {"FunctionName": "kestrel-daily", "ReservedConcurrentExecutions": 0}), calls)
        update = next(kw for name, kw in calls if name == "update_schedule")
        self.assertEqual(update["State"], "DISABLED")
        self.assertEqual(update["ScheduleExpressionTimezone"], "Europe/Amsterdam")
        self.assertIn("Kestrel stopped automatically", sent[0])
        self.assertIn("runs blocked", sent[0])

    def test_one_failure_does_not_stop_the_other_measures(self):
        calls, sent, _ = self.run_breaker(fail={"put_function_concurrency"})
        self.assertTrue(any(name == "update_schedule" for name, _ in calls))
        self.assertIn("blocking runs FAILED", sent[0])

    def test_ok_state_is_ignored(self):
        event = {"detail": {"alarmName": "x", "state": {"value": "OK"}}}
        calls, sent, result = self.run_breaker(event)
        self.assertEqual((calls, sent, result), ([], [], {"ignored": "x"}))


if __name__ == "__main__":
    unittest.main()
