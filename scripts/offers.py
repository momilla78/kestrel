"""Offers on S3, for the consultation page (scripts/build_page.py).

  pull <out.json>                    every offers/<fp>.json, posting text included
  pull-history <out.json>            seen.json and every presence/<date>.json (statistics)
  pull-runs <out.json>               runs/<date>.json plus duration and memory of each daily run
                                     (Lambda REPORT lines, CloudWatch keeps 30 days)
  push-evaluations <evaluated.json>  writes the assessment of offers that have none on S3 yet

Files go outside the repository: they hold posting texts. Configuration from the environment:
  KESTREL_BUCKET   the data bucket (Terraform output data_bucket)
  AWS_PROFILE      the AWS profile to use (e.g. an IAM Identity Center profile)
  AWS_REGION       default eu-central-1
  KESTREL_TZ       time zone of the daily run, default Europe/Amsterdam
"""
import datetime
import json
import os
import re
import sys
import zoneinfo
from pathlib import Path

import boto3

BUCKET = os.environ.get("KESTREL_BUCKET", "")
session = boto3.Session(region_name=os.environ.get("AWS_REGION", "eu-central-1"))
s3 = session.client("s3")
LOG_GROUP = "/aws/lambda/kestrel-daily"
TZ = zoneinfo.ZoneInfo(os.environ.get("KESTREL_TZ", "Europe/Amsterdam"))
REPORT = re.compile(r"Duration: ([\d.]+) ms.*Memory Size: (\d+) MB\s+Max Memory Used: (\d+) MB")


def _load(key: str) -> dict:
    return json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())


def pull(out: Path) -> None:
    keys = [o["Key"] for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix="offers/")
            for o in page.get("Contents", []) if o["Key"].endswith(".json")]
    rows = [_load(k) for k in keys]
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    assessed = sum(1 for r in rows if r.get("evaluation") and "error" not in r["evaluation"])
    print(f"{len(rows)} offers ({assessed} assessed) -> {out}")


def pull_history(out: Path) -> None:
    keys = [o["Key"] for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix="presence/")
            for o in page.get("Contents", []) if o["Key"].endswith(".json")]
    presence = {k.split("/")[1][:-5]: _load(k)["postings"] for k in keys}
    out.write_text(json.dumps({"seen": _load("seen.json"), "presence": presence}, ensure_ascii=False),
                   encoding="utf-8")
    print(f"seen.json + {len(presence)} days of presence -> {out}")


def pull_runs(out: Path) -> None:
    keys = [o["Key"] for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix="runs/")
            for o in page.get("Contents", []) if o["Key"].endswith(".json")]
    runs = {k.split("/")[1][:-5]: _load(k) for k in keys}
    pages = session.client("logs").get_paginator("filter_log_events").paginate(
        logGroupName=LOG_GROUP, filterPattern='"REPORT RequestId"')
    for event in (e for page in pages for e in page["events"]):
        m = REPORT.search(event["message"])
        day = datetime.datetime.fromtimestamp(event["timestamp"] / 1000, TZ).date().isoformat()
        if m and day in runs:  # the last REPORT of the day is the run that wrote runs/<day>.json
            runs[day]["lambda"] = {"seconds": round(float(m[1]) / 1000), "memory_mb": int(m[2]),
                                   "used_mb": int(m[3])}
    out.write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(runs)} runs ({sum('lambda' in r for r in runs.values())} with duration) -> {out}")


def push_evaluations(evaluated: Path) -> None:
    written = skipped = 0
    for r in json.loads(evaluated.read_text(encoding="utf-8")):
        ev = r.get("evaluation")
        key = f"offers/{r['fingerprint']}.json"
        current = _load(key)
        old = current.get("evaluation")
        if not ev or "error" in ev or (old and "error" not in old):
            skipped += 1  # never overwrite a current assessment
            continue
        s3.put_object(Bucket=BUCKET, Key=key, ContentType="application/json",
                      Body=json.dumps(current | {"evaluation": ev}, ensure_ascii=False).encode())
        written += 1
    print(f"{written} assessments written, {skipped} skipped")


if __name__ == "__main__":
    commands = {"pull": pull, "pull-history": pull_history, "pull-runs": pull_runs, "push-evaluations": push_evaluations}
    if len(sys.argv) != 3 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    if not BUCKET:
        sys.exit("set KESTREL_BUCKET to the data bucket (Terraform output data_bucket)")
    commands[sys.argv[1]](Path(sys.argv[2]))
