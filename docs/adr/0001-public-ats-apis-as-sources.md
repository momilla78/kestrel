# 0001 — Public ATS APIs as the only sources

**Status:** accepted

## Context

Postings can be collected from job aggregators, from the big job portals, or from each
employer's own careers page. Aggregators and portals are convenient but lag behind, repeat
postings, rank by what is promoted, and most of them forbid automated reading in their terms or
their `robots.txt`. Careers pages are the original source, but each one looks different.

Most employers do not build their careers page: it is served by an applicant tracking system
(Greenhouse, Ashby, Lever, Personio, Teamtailor, Workday…). Several of these publish the same
postings through a documented, public, read-only API or feed, precisely so that they can be
syndicated.

## Decision

Kestrel reads only the employers' own boards, through the public API or feed of their ATS, one
small reader per ATS (`src/kestrel/ats/`). A company is in the register with its ATS and its
board id. Aggregators are never a source.

Every request goes through one polite HTTP layer (`src/kestrel/http.py`):

- `robots.txt` is read and honoured as RFC 9309 defines it (longest match wins, Allow wins a
  tie); an unreachable `robots.txt` means "do not crawl";
- a generic user agent that never names the person searching;
- at least 2 seconds between two requests to the same host, more for the slower boards
  (Workday 10 s, Google 30 s, Microsoft 60 s), and an error stops that company for the day;
- HTTPS only; GET, plus POST only for the job searches that take their query as a JSON body.

A board behind anti-bot protection, or whose `robots.txt` disallows it, is marked `blocked` in
the register and never read. One without a public feed is marked `manual` and watched by hand.

## Consequences

- Fresh, complete postings with the employer's own text, at a few hundred requests a day.
- Adding an employer is a line in `companies.yaml`; adding an ATS is a reader of 30–100 lines.
- Some employers cannot be read at all. That is accepted: the protection is the employer's
  decision, and bypassing it is out of scope by design.
