"""amazon.jobs search JSON (the endpoint behind the public search page).
The slug is the ISO-3 country code, e.g. DEU."""
from datetime import datetime
from urllib.parse import urlencode

from ..http import FetchError, get_json
from ..models import Posting
from ..text import html_to_text

BASE = "https://www.amazon.jobs"
PAGE = 100
MAX_PAGES = 20  # 2,000 postings: a ceiling, so a changed API cannot loop forever


def page_url(country: str, offset: int) -> str:
    query = urlencode({"country": country, "result_limit": PAGE, "offset": offset, "sort": "recent"})
    return f"{BASE}/en/search.json?{query}"


def _date(value: str) -> str:
    try:
        return datetime.strptime(value.strip(), "%B %d, %Y").date().isoformat()
    except ValueError:
        return ""


def parse(company: str, payload: dict) -> list[Posting]:
    out = []
    for job in payload.get("jobs", []):
        sections = [("", job.get("description")),
                    ("Basic qualifications", job.get("basic_qualifications")),
                    ("Preferred qualifications", job.get("preferred_qualifications"))]
        text = "\n\n".join(f"{h}\n{html_to_text(b)}".strip() for h, b in sections if b)
        location = job.get("normalized_location") or job.get("location") or ""
        out.append(Posting(
            company=company,
            ats="amazon",
            source_id=str(job.get("id_icims") or job.get("id") or ""),
            title=(job.get("title") or "").strip(),
            location=location,
            url=BASE + (job.get("job_path") or ""),
            text=text,
            published=_date(job.get("posted_date") or ""),
            remote="virtual" in location.lower() or "remote" in location.lower(),
        ))
    return out


def fetch(company: str, country: str) -> list[Posting]:
    out: list[Posting] = []
    for page in range(MAX_PAGES):
        payload = get_json(page_url(country, page * PAGE))
        batch = parse(company, payload)
        out.extend(batch)
        if not batch or len(out) >= int(payload.get("hits") or 0):
            return out
    raise FetchError(f"{company}: more than {MAX_PAGES * PAGE} postings, stopping")
