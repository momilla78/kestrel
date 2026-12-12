# 0006 — A message every day, a full recap every three

**Status:** accepted

## Context

A daily list of offers is noise on most days and late on the good ones. Silence is worse: it
cannot be told apart from a broken job.

## Decision

- Every run posts to Slack. On most days it is a one-line status: postings read, new offers,
  how many are waiting, any source in error.
- The full recap (top five offers with score, decision and the location quote, then counts) goes
  out every three days, or at once when a new offer is an Apply.
- A source with errors, or that suddenly returns zero postings, for two days in a row raises one
  alert, then is listed as "still silent" without repeating the alert.
- Companies parked as "not yet" are still read, but their offers go in a separate summary every
  two weeks.

## Consequences

- A good offer is seen the same morning; the rest arrive in batches worth reading.
- A missing message is itself the alert that the run did not happen.
