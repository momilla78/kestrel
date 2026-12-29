"""Read the job boards of every approved company and print what is there.

Usage: python -m kestrel.fetch [--json out.json] [--register companies.yaml]
Local and read-only: step 1 of the funnel. A board that fails is reported and
skipped, never silently: the count of failures is part of the output.
"""
import argparse
import collections
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import companies as reg
from . import profile
from .ats import READERS
from .http import FetchError
from .models import Posting, dedupe
from .screen import labels, screen

# The company register: $KESTREL_REGISTER, else companies.yaml in the profile directory.
REGISTER = Path(os.environ.get("KESTREL_REGISTER") or profile.directory() / "companies.yaml")


MAX_DOWN = 5  # failures in a row on one ATS before the rest of it is skipped
# Approved companies that are deliberately not read, with the reason shown on every run.
NOT_READ = {
    "blocked": "robots.txt or anti-bot protection: not read on purpose",
    "manual": "no public job feed: watched by hand",
}


def _read(c) -> tuple[list[Posting] | None, str | None]:
    """One company's postings, or None and the error message."""
    try:
        found = READERS[c.ats].fetch(c.name, c.ats_slug)
    except FetchError as e:
        return None, f"{c.name}: {e}"
    except Exception as e:  # a cut connection, an unexpected answer: this company only, never the run
        return None, f"{c.name}: {type(e).__name__}: {str(e)[:120]}"
    print(f"{c.name:<20} {len(found):>4} postings", file=sys.stderr)
    return found, None


def _read_group(group: list) -> list[tuple[str, tuple[list[Posting] | None, str | None]]]:
    """One ATS, company after company. After MAX_DOWN failures in a row the rest is skipped for
    today: with 20 s a timeout, 62 companies on a dead host would use up the 15 minutes."""
    out: list[tuple[str, tuple[list[Posting] | None, str | None]]] = []
    down = 0
    for c in group:
        if down >= MAX_DOWN:
            out.append((c.name, (None, f"{c.name}: skipped, {c.ats} failed {MAX_DOWN} times in a row")))
            continue
        result = _read(c)
        down = down + 1 if result[1] else 0
        out.append((c.name, result))
    return out


def fetch_all(register: Path) -> tuple[list[Posting], list[str], dict[str, int | None]]:
    """Postings after dedupe, error messages, and per-company counts (None = error).

    One thread per ATS, reading its companies one after the other: companies on the same
    ATS share its host, which http.py spaces anyway; different ATSs are different hosts, so
    they are read at the same time. Results are put back in register order."""
    errors: list[str] = []
    counts: dict[str, int | None] = {}
    groups: dict[str, list] = {}
    todo = []
    for c in reg.approved(reg.load(register)):
        if c.ats in NOT_READ:
            print(f"{c.name:<20}  not read: {NOT_READ[c.ats]}", file=sys.stderr)
        elif c.ats not in READERS:
            errors.append(f"{c.name}: no reader for ats '{c.ats}' yet")
            counts[c.name] = None
        else:
            groups.setdefault(c.ats, []).append(c)
            todo.append(c)

    results: dict[str, tuple[list[Posting] | None, str | None]] = {}
    if groups:
        with ThreadPoolExecutor(max_workers=len(groups)) as pool:
            for done in pool.map(_read_group, groups.values()):
                results.update(done)

    postings: list[Posting] = []
    for c in todo:
        found, error = results[c.name]
        if error:
            errors.append(error)
            counts[c.name] = None
        else:
            found = found or []  # a reader without an error always returns a list
            postings.extend(found)
            counts[c.name] = len(found)
    return dedupe(postings), errors, counts


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", type=Path, help="write all postings to this file")
    ap.add_argument("--register", type=Path, default=REGISTER)
    args = ap.parse_args()

    postings, errors, _ = fetch_all(args.register)
    screened = [(p, screen(p)) for p in postings]
    kept = [(p, s) for p, s in screened if s.keep]
    print(f"\n{len(postings)} postings after dedupe, {len(kept)} kept by the filter, "
          f"{len(errors)} sources in error", file=sys.stderr)
    for reason, n in collections.Counter(s.reason for _, s in screened if not s.keep).most_common():
        print(f"  dropped {n:>5}  {reason}", file=sys.stderr)
    for where, n in collections.Counter(s.place for _, s in kept).most_common():
        print(f"  kept    {n:>5}  {labels()[where]}", file=sys.stderr)
    for e in errors:
        print(f"  ERROR {e}", file=sys.stderr)
    if args.json:
        rows = [p.to_dict() | {"keep": s.keep, "drop_reason": s.reason, "place": s.place}
                for p, s in screened]
        args.json.write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
