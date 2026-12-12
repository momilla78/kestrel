"""Microsoft careers (apply.careers.microsoft.com, Eightfold), read through the search API that
its robots.txt allows (/api/pcsx). The slug is the location searched, e.g. "Netherlands".

Only the first search page is read (the 10 newest postings): from AWS the API answered 429 to the
second page 30 s after the first. Slow on purpose: the text is read only for postings
whose title and place pass the filter, 60 s between requests, and an error stops the company for
the day (reported, never retried)."""
import datetime
import re
from urllib.parse import urlencode

from ..http import FetchError, get_json
from ..models import Posting
from ..screen import screen
from ..text import html_to_text

API = "https://apply.careers.microsoft.com/api/pcsx"
SITE = "https://apply.careers.microsoft.com"
INTERVAL_S = 60.0  # 429 at 10 s locally and at 30 s from AWS
_SLUG = re.compile(r"[A-Za-z][A-Za-z ,.-]{1,60}")


def search_url(location: str, start: int) -> str:
    if not _SLUG.fullmatch(location or ""):
        raise FetchError(f"microsoft slug must be a location name, got {location!r}")
    return f"{API}/search?" + urlencode({"domain": "microsoft.com", "query": "", "location": location,
                                         "start": start})


def _date(ts) -> str:
    try:
        return datetime.datetime.fromtimestamp(int(ts), datetime.timezone.utc).date().isoformat()
    except (TypeError, ValueError, OverflowError):
        return ""


def parse_position(company: str, pos: dict, text: str = "") -> Posting:
    option = (pos.get("workLocationOption") or "").lower()
    return Posting(
        company=company,
        ats="microsoft",
        source_id=str(pos.get("displayJobId") or pos.get("id") or ""),
        title=(pos.get("name") or "").strip(),
        location="; ".join(pos.get("locations") or []),
        url=pos.get("publicUrl") or SITE + (pos.get("positionUrl") or ""),
        text=text,
        published=_date(pos.get("postedTs")),
        remote=option == "remote",
    )


def detail_text(info: dict) -> str:
    """The description, plus the work-site and travel lines Microsoft keeps apart from it."""
    extra = [f"{label}: {info[key]}" for label, key in (("Work site", "efcustomTextWorkSite"),
                                                        ("Travel", "efcustomTextRequiredTravel"))
             if info.get(key)]
    return "\n".join(extra + [html_to_text(info.get("jobDescription") or "")]).strip()


def fetch(company: str, location: str) -> list[Posting]:
    data = (get_json(search_url(location, 0), INTERVAL_S) or {}).get("data") or {}
    positions = {str(p["id"]): p for p in data.get("positions") or [] if p.get("id")}
    out = []
    for pid, pos in positions.items():
        stub = parse_position(company, pos)
        if screen(stub).keep:
            url = f"{API}/position_details?" + urlencode({"position_id": pid, "domain": "microsoft.com", "hl": "en"})
            info = (get_json(url, INTERVAL_S) or {}).get("data") or {}
            stub = parse_position(company, pos | {k: info[k] for k in ("publicUrl",) if info.get(k)}, detail_text(info))
        out.append(stub)
    return out
