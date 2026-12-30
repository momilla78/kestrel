# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

Hardening after a security review, and fixes to runs that stop half-way and to misread postings.
Some postings that used to be discarded are now kept, to be verified.

### Security
- HTTP redirects keep the rules of the first request (https, the new host's `robots.txt`,
  spacing); answers over 20 MB are refused.
- The posting reaches the model inside `<posting>` tags as untrusted data; text addressed to a
  model is flagged in the checks.
- The daily function may write only its own state keys in S3 and is denied writing `criteria.md`.
- Circuit breaker alarms now sum a rolling hour, as described, instead of each 5 minutes.
- Incomplete multipart uploads expire after 7 days.
- XML feeds with a DOCTYPE are refused; `robots.txt` patterns are matched in linear time.
- Dependencies: `requirements.in` compiled into a hashed `requirements.txt`, installed with
  `--require-hashes`; `pip-audit` and a freshness check in CI; Dependabot weekly.
- CI: every action pinned to a commit SHA; gitleaks on every push, and over the whole history
  in a weekly and a manual run.

### Fixed
- One broken board no longer fails the run; after five failures in a row on one ATS, the rest of it
  is skipped for the day.
- A model call that fails is tried again in the next runs, three times at most, and the status line
  says so. Offers assessed late appear in the next recap.
- A run that stops half-way is tried once more by Lambda, and offers already assessed are not paid
  for twice.
- "Reposted" is shown only when another posting had the same title.
- Language rule: a country or an adjective ("Dutch retailers", "our Dutch team") is no longer read
  as a language requirement, and "not required" is understood.
- Salary removal keeps the sentences of a long paragraph that say nothing about pay.
- Location: a discard is lifted, to be verified, when its quote is not in the posting or places the
  job in the home area; remote work said only in the title or the text is now seen.
- The page no longer loses "Not yet" on a parked company when another choice changes.

### Changed
- The text fingerprint used for reposts is about five times faster, with identical values.
- Terraform 1.11 or later (was 1.5.7). The state is locked with a file in S3 instead of a DynamoDB
  table: in an existing `backend.hcl` put `use_lockfile = true` in place of `dynamodb_table`, then
  `init -reconfigure`. After a plan without changes the old table can be deleted.
- The Lambda package includes boto3, so production runs the versions tested in CI.
- `daily.run` and the page build split into named steps (same output, checked against the
  previous code).
- ruff and mypy in CI.

### Added
- `scripts/check-not-ignored.sh` also fails on a file that `.gitignore` excludes but git tracks.
- Personal data check: terms are also found next to an underscore, and in binary files,
  compiled ones included.
  A term with accents is found whatever its case.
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
