# 0002 — No headless browser in the pipeline

**Status:** accepted

## Context

Some careers sites render postings with JavaScript, or sit behind bot protection that a real
browser can get past. A headless browser in a container would read more sites.

## Decision

The daily run is plain Python in a Lambda function: `urllib`, the standard library's HTML and XML
parsers, and PyYAML. No browser, no container image. Where an ATS has no API but publishes
structured data for search engines (Workday's schema.org `JobPosting`), that data is read from
the public page with an ordinary request.

## Consequences

- A deployment package of a few MB and a daily run well within the Lambda free tier
  (at most 15 minutes at 1 GB a day).
- No temptation to bypass bot protection: a site that needs a browser to be read is `blocked`
  or `manual` (ADR 0001).
- Fewer sites covered: the employers that cannot be read this way are a list checked by hand.
