"""AWS Lambda entry point, started by EventBridge Scheduler every morning."""
import datetime
import os

import boto3

from . import companies, evaluate
from .daily import run
from .fetch import REGISTER, fetch_all
from .notify import post
from .state import S3Store

# The build packages the profile directory (criteria.md, profile.yaml, companies.yaml) with the
# code (scripts/build_lambda.sh). A criteria.md uploaded to the bucket at this key replaces the
# packaged one, so the criteria can be tuned without a deploy.
CRITERIA_KEY = "criteria.md"


def _criteria(bucket: str) -> str | None:
    s3 = boto3.client("s3")
    try:
        return s3.get_object(Bucket=bucket, Key=CRITERIA_KEY)["Body"].read().decode("utf-8")
    except s3.exceptions.NoSuchKey:
        return None


def lambda_handler(event, context):
    webhook = boto3.client("ssm").get_parameter(
        Name=os.environ["WEBHOOK_PARAMETER"], WithDecryption=True
    )["Parameter"]["Value"]
    postings, errors, counts = fetch_all(REGISTER)
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    # An empty KESTREL_MODEL switches the assessment off: no model call at all.
    evaluator = None
    model = os.environ.get("KESTREL_MODEL", "")
    if model:
        client = evaluate.make_client(model=model)
        system = evaluate.system_prompt(_criteria(os.environ["BUCKET"]))
        evaluator = lambda p: evaluate.evaluate(client, p, system, model)  # noqa: E731
    text = run(S3Store(os.environ["BUCKET"]), postings, errors, counts, today,
               post=lambda message: post(webhook, message), evaluator=evaluator,
               time_left=lambda: context.get_remaining_time_in_millis() / 1000,
               parked=frozenset(c.name for c in companies.approved(companies.load(REGISTER)) if c.not_yet))
    # The recap holds only titles and links already public on the boards.
    print(text)
    return {"ok": True}
