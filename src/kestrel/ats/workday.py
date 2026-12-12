"""Workday careers sites (<tenant>.wdN.myworkdayjobs.com), read through the JSON search behind
the public page. The slug is "<tenant>.wdN/<site>", e.g. "zendesk.wd1/zendesk".

Workday sits behind Cloudflare and its internal job-detail API answers 429 to automated
reads, so the text comes from the public posting page instead (allowed by robots.txt), from
the schema.org JobPosting data it publishes for search engines. The reader is slow on purpose:
only the home area and remote-in-the-home-country locations are asked for (the site's own location filter),
pages are read only for postings whose title and place pass the filter, 10 s apart, and an
error stops the company for the day (reported, never retried). Postings the filter
drops keep an empty text. Remote postings filed under another country (e.g. "Remote, EMEA" in
Dublin) are not seen."""
import dataclasses
import json
import re

from .. import profile
from ..http import FetchError, get_bytes, post_json
from ..models import Posting
from ..screen import screen
from ..text import html_to_text

INTERVAL_S = 10.0

_SLUG = re.compile(r"([a-z0-9-]+)\.(wd\d{1,3})/([A-Za-z0-9_-]+)")
PAGE = 20          # the most Workday returns per search
MAX_PAGES = 15     # 300 postings in the home area: a ceiling, so a changed API cannot loop forever
_REMOTE = re.compile(r"remote|flexible|home|\ball\b", re.I)
_N_LOCATIONS = re.compile(r"\d+ Locations", re.I)
_LD_JSON = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


def base(slug: str) -> tuple[str, str]:
    """(site root, search API root) for a slug."""
    m = _SLUG.fullmatch(slug or "")
    if not m:
        raise FetchError(f"workday slug must be '<tenant>.wdN/<site>', got {slug!r}")
    tenant, wd, site = m.groups()
    root = f"https://{tenant}.{wd}.myworkdayjobs.com"
    return f"{root}/{site}", f"{root}/wday/cxs/{tenant}/{site}"


def wanted(descriptor: str) -> bool:
    """A location value worth reading: the home area, or remote anywhere in the home country."""
    p = profile.load()
    return bool(p.home.search(descriptor) or (p.country.search(descriptor) and _REMOTE.search(descriptor)))


def location_filter(facets: list) -> dict[str, list[str]]:
    """{facet parameter: [value ids]} for the wanted values of the site's location facets."""
    out: dict[str, list[str]] = {}

    def walk(items: list, param: str) -> None:
        for f in items:
            p = f.get("facetParameter") or param
            for v in f.get("values") or []:
                if "values" in v:
                    walk([v], v.get("facetParameter") or p)
                elif p == "locations" and wanted(v.get("descriptor") or "") and v.get("id"):
                    out.setdefault(p, []).append(v["id"])

    walk(facets, "")
    return out


def parse_item(company: str, site: str, item: dict) -> Posting:
    """A posting from the search list: title and place, no text yet."""
    path = item.get("externalPath") or ""
    bullets = item.get("bulletFields") or []
    return Posting(company=company, ats="workday", source_id=str(bullets[0] if bullets else path),
                   title=(item.get("title") or "").strip(), location=(item.get("locationsText") or "").strip(),
                   url=site + path, text="", published="", remote=False)


def job_posting(html: str) -> dict:
    """The schema.org JobPosting the public page publishes for search engines."""
    for block in _LD_JSON.findall(html):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return data
    raise FetchError("no JobPosting data on the page")


def _place(data: dict) -> str:
    where = data.get("jobLocation")
    where = where[0] if isinstance(where, list) and where else where
    if not isinstance(where, dict) or not isinstance(where.get("address"), dict):
        return ""
    address = where["address"]
    return ", ".join(x for x in (address.get("addressLocality"), address.get("addressCountry")) if x)


def parse_detail(stub: Posting, html: str) -> Posting:
    data = job_posting(html)
    location = stub.location if stub.location and not _N_LOCATIONS.fullmatch(stub.location) else _place(data)
    return dataclasses.replace(
        stub,
        title=(data.get("title") or stub.title).strip(),
        location=location,
        text=html_to_text(data.get("description") or ""),
        published=(data.get("datePosted") or "")[:10],
        remote=data.get("jobLocationType") == "TELECOMMUTE" or "remote" in location.lower(),
    )


def fetch(company: str, slug: str) -> list[Posting]:
    site, api = base(slug)
    search = f"{api}/jobs"
    first = post_json(search, {"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""}, INTERVAL_S)
    facets = location_filter(first.get("facets") or [])
    if not facets:
        return []  # nothing in the home area or remote in the country today
    items: dict[str, dict] = {}
    total = None
    for page in range(MAX_PAGES):
        payload = post_json(search, {"appliedFacets": facets, "limit": PAGE, "offset": page * PAGE,
                                     "searchText": ""}, INTERVAL_S)
        if total is None:  # Workday gives the total on the first page only
            total = int(payload.get("total") or 0)
        batch = [j for j in payload.get("jobPostings") or [] if j.get("externalPath")]
        items.update((j["externalPath"], j) for j in batch)
        if not batch or len(items) >= total:
            break
    else:
        raise FetchError(f"{company}: more than {MAX_PAGES * PAGE} postings in the home area, stopping")
    out = []
    for path, item in items.items():
        stub = parse_item(company, site, item)
        out.append(parse_detail(stub, get_bytes(stub.url, "text/html", min_interval=INTERVAL_S).decode("utf-8", "replace"))
                   if screen(stub).keep else stub)
    return out
