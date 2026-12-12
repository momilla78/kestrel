# 0003 — One model call per new posting, on Bedrock, checked in code

**Status:** accepted

## Context

Reading every new posting against a personal profile is the slow part of a job search, and the
part a language model does well. It is also where cost, privacy and reliability can go wrong: a
model can be called too often, receive data it should not, or answer confidently and wrongly.

## Decision

- **Only new postings that survived the filter in code reach the model**, once each: a few to a
  few dozen a day, at most 40 per run (`MAX_EVALS` in `daily.py`).
- **Amazon Bedrock, in the deployment's own Region and account.** Postings and the criteria do not
  leave the AWS account. The model is a setting (`model_profile` in Terraform), not a code change:
  Claude models go through the Anthropic SDK with a JSON schema and a cached system prompt; any
  other Bedrock model goes through the Converse API with a forced tool carrying the same schema,
  and its output is validated in code.
- **The criteria are plain text** (`criteria.md`), written by the person searching; the structured
  rules (titles, places, languages, thresholds) are in `profile.yaml`.
- **Salary never reaches the model**: salary lines are removed before the call. A "probably not
  worth it" label is computed in code from the removed figures, and only the label survives.
- **The answer is checked in code before anyone sees it.** Every quote must be found verbatim in
  the posting, or the verdict falls back to "unclear". Language requirements are matched with
  rules that a misreading model cannot override. The decision is recomputed from the score and
  the thresholds.

## Consequences

- A model bill of cents a day, bounded by the run limit and by the circuit breaker (ADR 0005).
- The verdict card shows evidence (quotes) rather than opinions, and the checks that changed it.
- The checks in code encode lessons from wrong answers; each one is a unit test.
