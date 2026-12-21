"""Lever public Postings API (github.com/lever/postings-api). The slug is the board name, or
"eu/<name>" for boards on Lever's EU instance (jobs.eu.lever.co)."""
import datetime
import re

from ..http import FetchError, get_json
from ..models import Posting
from ..text import html_to_text

API = {"": "https://api.lever.co/v0/postings/", "eu": "https://api.eu.lever.co/v0/postings/"}
_SLUG = re.compile(r"(?:(eu)/)?([A-Za-z0-9-]{1,80})")


def board_url(slug: str) -> str:
    m = _SLUG.fullmatch(slug or "")
    if not m:
        raise FetchError(f"lever slug must be '<name>' or 'eu/<name>', got {slug!r}")
    return f"{API[m.group(1) or '']}{m.group(2)}?mode=json"


def _date(ms) -> str:
    try:
        return datetime.datetime.fromtimestamp(int(ms) / 1000, datetime.UTC).date().isoformat()
    except (TypeError, ValueError, OverflowError):
        return ""


def parse(company: str, payload: list) -> list[Posting]:
    out = []
    for job in payload if isinstance(payload, list) else []:
        cats = job.get("categories") or {}
        places = [cats.get("location") or ""] + [p for p in cats.get("allLocations") or [] if p != cats.get("location")]
        # "additional" is left out on purpose: Lever boards put the salary there, and salary stays out.
        lists = [f"{part.get('text') or ''}\n{html_to_text(part.get('content') or '')}".strip()
                 for part in job.get("lists") or []]
        out.append(Posting(
            company=company,
            ats="lever",
            source_id=str(job.get("id") or ""),
            title=(job.get("text") or "").strip(),
            location="; ".join(p for p in places if p),
            url=job.get("hostedUrl") or "",
            text="\n\n".join(t for t in [(job.get("descriptionPlain") or "").strip(), *lists] if t),
            published=_date(job.get("createdAt")),
            remote=(job.get("workplaceType") or "").lower() == "remote",
        ))
    return out


def fetch(company: str, slug: str) -> list[Posting]:
    payload = get_json(board_url(slug))
    if not isinstance(payload, list):
        raise FetchError(f"{company}: Lever board not found ({slug})")
    return parse(company, payload)
