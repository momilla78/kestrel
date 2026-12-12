"""Teamtailor public RSS feed (<careers site>/jobs.rss). The slug is the site's host name."""
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from ..http import FetchError, get_bytes
from ..models import Posting
from ..text import html_to_text

TT = "{https://teamtailor.com/locations}"


def board_url(host: str) -> str:
    if "/" in host or not host:
        raise FetchError(f"teamtailor slug must be a bare host name, got {host!r}")
    return f"https://{host}/jobs.rss"


def _date(value: str) -> str:
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (TypeError, ValueError):
        return ""


def parse(company: str, xml_bytes: bytes) -> list[Posting]:
    # The stdlib parser is safe against entity-expansion bombs with the expat
    # bundled in Python 3.11+, and the feed is plain RSS without DTDs.
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        raise FetchError(f"{company}: feed is not valid XML ({e})") from e
    out = []
    for item in root.iter("item"):
        places = []
        for loc in item.iter(f"{TT}location"):
            parts = [(loc.findtext(f"{TT}{k}") or "").strip() for k in ("city", "country")]
            places.append(", ".join(p for p in parts if p))
        remote_status = (item.findtext("remoteStatus") or "none").strip().lower()
        out.append(Posting(
            company=company,
            ats="teamtailor",
            source_id=(item.findtext("guid") or "").strip(),
            title=(item.findtext("title") or "").strip(),
            location="; ".join(p for p in places if p),
            url=(item.findtext("link") or "").strip(),
            text=html_to_text(item.findtext("description") or ""),
            published=_date(item.findtext("pubDate") or ""),
            remote=remote_status == "fully",  # "hybrid" is not remote
        ))
    return out


def fetch(company: str, slug: str) -> list[Posting]:
    return parse(company, get_bytes(board_url(slug), "application/rss+xml"))
