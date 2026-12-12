"""Greenhouse public Job Board API (developers.greenhouse.io/job-board.html)."""
from urllib.parse import quote

from ..http import get_json
from ..models import Posting
from ..text import html_to_text

URL = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"


def board_url(slug: str) -> str:
    return URL.format(slug=quote(slug, safe=""))


def parse(company: str, payload: dict) -> list[Posting]:
    out = []
    for job in payload.get("jobs", []):
        location = (job.get("location") or {}).get("name", "")
        out.append(Posting(
            company=company,
            ats="greenhouse",
            source_id=str(job.get("id", "")),
            title=(job.get("title") or "").strip(),
            location=location,
            url=job.get("absolute_url") or "",
            text=html_to_text(job.get("content") or ""),
            published=(job.get("first_published") or job.get("updated_at") or "")[:10],
            remote="remote" in location.lower(),
        ))
    return out


def fetch(company: str, slug: str) -> list[Posting]:
    return parse(company, get_json(board_url(slug)))
