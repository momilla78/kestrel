"""Google careers (google.com/about/careers), read from the first page of a few searches.

Google's robots.txt lets every crawler read the results page but not its pagination (?page=),
so each search is read once, first page only (at most 20 postings). The page carries every
posting in full (responsibilities, qualifications, places) in its embedded data: no detail
requests. The slug is "<location> | <query>; <query>; ...", e.g.
"Amsterdam, Netherlands | site reliability; platform engineer"."""
import datetime
import json
import re
from urllib.parse import urlencode

from ..http import FetchError, get_bytes
from ..models import Posting
from ..text import html_to_text

RESULTS = "https://www.google.com/about/careers/applications/jobs/results"
INTERVAL_S = 30.0
MAX_QUERIES = 6
_TEXT = re.compile(r"[A-Za-z][A-Za-z0-9 ,.&/-]{1,60}")
_CALLBACK = re.compile(r"AF_initDataCallback\(\{key: 'ds:\d+', hash: '\d+', data:(.*?), sideChannel: \{\}\}\);</script>", re.S)


def searches(slug: str) -> list[str]:
    """Search URLs for a slug; refuses anything but plain words."""
    location, _, queries = (slug or "").partition("|")
    location, queries = location.strip(), [q.strip() for q in queries.split(";") if q.strip()]
    if not _TEXT.fullmatch(location) or not queries or len(queries) > MAX_QUERIES \
            or not all(_TEXT.fullmatch(q) for q in queries):
        raise FetchError(f"google slug must be '<location> | <query>; <query>', got {slug!r}")
    return [f"{RESULTS}?" + urlencode({"location": location, "q": q}) for q in queries]


def _html(field) -> str:
    return html_to_text(field[1]) if isinstance(field, list) and len(field) > 1 and field[1] else ""


def _date(field) -> str:
    try:
        return datetime.datetime.fromtimestamp(int(field[0]), datetime.timezone.utc).date().isoformat()
    except (TypeError, ValueError, IndexError, OverflowError):
        return ""


def _slugify(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def jobs_on_page(page: str) -> list[list]:
    """The job rows of the page's embedded data: the block whose first item is a list of rows
    starting with a numeric id and a title."""
    for block in _CALLBACK.findall(page):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        rows = data[0] if isinstance(data, list) and data and isinstance(data[0], list) else None
        if rows is not None and all(isinstance(r, list) and len(r) > 9 and str(r[0]).isdigit() for r in rows):
            return rows
    raise FetchError("no job data on the results page")


def parse_row(company: str, row: list) -> Posting:
    places = [p[0] for p in row[9] or [] if isinstance(p, list) and p and p[0]]
    title = (row[1] or "").strip()
    sections = [("About the job", row[10] if len(row) > 10 else None), ("Responsibilities", row[3]),
                ("Qualifications", row[4]), ("", row[18] if len(row) > 18 else None)]
    text = "\n\n".join(f"{h}\n{_html(f)}".strip() for h, f in sections if _html(f))
    return Posting(
        company=company,
        ats="google",
        source_id=str(row[0]),
        title=title,
        location="; ".join(places),
        url=f"{RESULTS}/{row[0]}-{_slugify(title)}",
        text=text,
        published=_date(row[12]) if len(row) > 12 else "",
        remote=any("remote" in p.lower() for p in places),
    )


def fetch(company: str, slug: str) -> list[Posting]:
    out: dict[str, Posting] = {}
    for url in searches(slug):
        page = get_bytes(url, "text/html", min_interval=INTERVAL_S).decode("utf-8", "replace")
        for row in jobs_on_page(page):
            out.setdefault(str(row[0]), parse_row(company, row))
    return list(out.values())
