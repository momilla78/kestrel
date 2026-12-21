# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

Hardening after a security review. No change to what the pipeline finds or reports.

### Security
- HTTP redirects keep the rules of the first request (https, the new host's `robots.txt`,
  spacing); answers over 20 MB are refused.
- The posting reaches the model inside `<posting>` tags as untrusted data; text addressed to a
  model is flagged in the checks.
- The daily function may write only its own state keys in S3 and is denied writing `criteria.md`.
- Circuit breaker alarms now sum a rolling hour, as described, instead of each 5 minutes.
- Incomplete multipart uploads expire after 7 days.
- Dependencies: `requirements.in` compiled into a hashed `requirements.txt`, installed with
  `--require-hashes`; `pip-audit` and a freshness check in CI; Dependabot weekly.
- CI: every action pinned to a commit SHA; gitleaks on every push, and over the whole history
  in a weekly and a manual run.

### Changed
- `daily.run` and the page build split into named steps (same output, checked against the
  previous code).
- ruff and mypy in CI.

### Added
- Tests: every dynamic link in the page template goes through the https guard; the thresholds
  and blocking filters in `criteria.md` match the code.

## [0.1.0] — 2026-12-12

Initial public release.

- Daily read-only pipeline on AWS: EventBridge Scheduler → Lambda → Amazon Bedrock → S3 → Slack,
  deployed with Terraform.
- Readers for Greenhouse, Ashby, Lever, Personio, Teamtailor and Workday boards, plus the Amazon,
  Google and Microsoft careers sites; `robots.txt` honoured, generic user agent, spaced requests.
- Funnel: read, deduplicate by fingerprint, filter in code, one model call per new posting with
  checks in code, decision by a person.
- Search profile as configuration (`criteria.md`, `profile.yaml`, `companies.yaml`), with a
  fictional sample persona in `examples/`.
- Circuit breaker on runaway runs and model calls; monthly budget with alerts and an automatic
  stop of the daily function at 100%; manual re-arm.
- No default model: the Bedrock model is a required choice (an Anthropic or an open-weight model).
- Consultation page with Yes / No labels, company review (approve, not yet, reject) with ratings
  scored in code, companies to watch by hand, statistics and an architecture view.
- Offline demo on recorded data: `python -m kestrel.demo`.
