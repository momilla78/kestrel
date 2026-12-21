"""Ashby public job board API (developers.ashbyhq.com, Job Postings API)."""
from urllib.parse import quote

from ..http import get_json
from ..models import Posting

# Compensation is left out on purpose: salary stays out of Kestrel.
URL = "https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=false"


def board_url(slug: str) -> str:
    return URL.format(slug=quote(slug, safe=""))


def parse(company: str, payload: dict) -> list[Posting]:
    out = []
    for job in payload.get("jobs", []):
        if job.get("isListed") is False:
            continue
        locations = [job.get("location") or ""]
        locations += [s.get("location", "") for s in job.get("secondaryLocations") or []]
        out.append(Posting(
            company=company,
            ats="ashby",
            source_id=str(job.get("id", "")),
            title=(job.get("title") or "").strip(),
            location="; ".join(loc for loc in locations if loc),
            url=job.get("jobUrl") or "",
            text=(job.get("descriptionPlain") or "").strip(),
            published=(job.get("publishedAt") or "")[:10],
            remote=bool(job.get("isRemote")) or job.get("workplaceType") == "Remote",
        ))
    return out


def fetch(company: str, slug: str) -> list[Posting]:
    return parse(company, get_json(board_url(slug)))
