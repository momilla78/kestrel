# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/).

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
