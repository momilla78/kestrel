"""Personio public XML feed (https://<slug>.jobs.personio.de/xml). The slug is the sub-domain."""
import re
import xml.etree.ElementTree as ET
from dataclasses import replace

from ..http import FetchError, get_bytes
from ..models import Posting
from ..text import html_to_text

_SLUG = re.compile(r"[a-z0-9-]+")


def board_url(slug: str, language: str = "en") -> str:
    if not _SLUG.fullmatch(slug or ""):
        raise FetchError(f"personio slug must be the bare sub-domain, got {slug!r}")
    return f"https://{slug}.jobs.personio.de/xml?language={language}"


def parse(company: str, slug: str, xml_bytes: bytes) -> list[Posting]:
    # Stdlib parser: safe against entity expansion with the expat bundled in Python 3.11+.
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        raise FetchError(f"{company}: feed is not valid XML ({e})") from e
    out = []
    for pos in root.iter("position"):
        offices = [pos.findtext("office") or ""] + [o.text or "" for o in pos.iterfind("additionalOffices/office")]
        offices = [o.strip() for o in offices if o and o.strip()]
        text = "\n\n".join(f"{(d.findtext('name') or '').strip()}\n{html_to_text(d.findtext('value') or '')}".strip()
                           for d in pos.iterfind("jobDescriptions/jobDescription"))
        job_id = (pos.findtext("id") or "").strip()
        out.append(Posting(
            company=company,
            ats="personio",
            source_id=job_id,
            title=(pos.findtext("name") or "").strip(),
            location="; ".join(offices),
            url=f"https://{slug}.jobs.personio.de/job/{job_id}",
            text=text,
            published=(pos.findtext("createdAt") or "")[:10],
            remote=any("remote" in o.lower() for o in offices) and len(offices) == 1,
        ))
    return out


def fetch(company: str, slug: str) -> list[Posting]:
    """The English feed leaves the description empty for postings written only in German:
    those take their text from the German feed (Personio is used mostly by German companies)."""
    postings = parse(company, slug, get_bytes(board_url(slug), "application/xml"))
    if all(p.text for p in postings):
        return postings
    german = {p.source_id: p.text for p in parse(company, slug, get_bytes(board_url(slug, "de"), "application/xml"))}
    return [p if p.text else replace(p, text=german.get(p.source_id, "")) for p in postings]
