# 0004 — Deduplicate by content fingerprint

**Status:** accepted

## Context

The same posting appears under several ids: on two boards of the same employer, in two locations,
or withdrawn and republished to look fresh. An id-based "seen" list would show it again each time.

## Decision

Each posting has three keys (`src/kestrel/models.py`):

- a **fingerprint**: SHA-256 of the normalised company, title and text (case, punctuation and
  gender suffixes such as "(m/f/d)" removed). Same fingerprint, same posting, whatever its id or
  URL. This is what "new" means;
- a **title key**: company and title only, to say "reposted" when the text was edited;
- a 64-bit **SimHash** of the text, so the statistics can group near-identical texts that differ
  by a few words and measure how long a posting really stays open.

## Consequences

- A repost is not a new offer, and it is labelled as a repost when the text changed.
- Lifetime statistics per company ("open 60+ days", "reposted three times") come for free from
  the daily presence files.
- An employer that rewrites a posting substantially produces a new offer. That is accepted: the
  content changed.
