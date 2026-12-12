# 0005 — An automatic circuit breaker, a manual re-arm

**Status:** accepted

## Context

A scheduled job that calls a paid model can run away: a retry loop, a board that suddenly lists
thousands of postings, a bug. Reading a Slack alert and reacting takes hours; a runaway takes
minutes.

## Decision

Two CloudWatch alarms watch the deployment: the daily function running more than 3 times in an
hour, and more model calls than a set limit in an hour. Either one, through EventBridge, starts a
small breaker function that

1. sets the daily function's reserved concurrency to 0, so it cannot run whoever invokes it;
2. disables the schedule;
3. posts the reason to Slack.

Each step is attempted independently and reported. Switching back on is manual only
(`scripts/rearm.py`), after reading why it tripped. Inside a run, the per-run model limit and a
time guard bound the work further.

Above both sits a monthly hard limit: an AWS Budgets budget (`monthly_budget_usd`) alerts at 80%
and 100% of actual spend, and at 100% a budget action attaches a deny-all policy to the daily
function's role. `scripts/rearm.py` detaches it as well.

## Consequences

- The worst case is bounded by the alarm thresholds, not by how fast someone reads Slack.
- The month is bounded by the budget, but only with hours of delay: AWS cost data arrives late,
  so the budget is the ceiling and the alarms are the fast reaction. The budget watches the whole
  account, which is why Kestrel expects an account of its own.
- The budget and its action are tested with `terraform validate`, not yet exercised end to end.
- A `terraform apply` after a trip shows the stopped function and schedule as drift and would
  switch them back on: the plan must be read.
