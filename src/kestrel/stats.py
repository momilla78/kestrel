"""Statistics datasets for the consultation page (README, "Statistics").

Flat tables, one dict per row, every attribute a column: the page's pivot table can group,
filter and count any of them. A new metric is a new column here; nothing else changes, and
history is recomputed from what S3 keeps (offers/, presence/, seen.json).

  offers    one row per relevant offer: assessment, place, dates (your labels join in the page)
  tags      one row per offer and tag: gaps, strengths, role family (labels' reasons join in the page)
  lifetime  one row per posting group read on the boards (kept or not): days present, reposts
"""
import datetime


NEAR = 6  # SimHash bits: at most this many different = the same text with small edits


def _bucket(score) -> str:
    if score is None:
        return "not assessed"
    return "75+" if score >= 75 else "60-74" if score >= 60 else "40-59" if score >= 40 else "0-39"


def _week(day: str) -> str:
    if not day:
        return ""
    y, w, _ = datetime.date.fromisoformat(day).isocalendar()
    return f"{y}-W{w:02d}"


def offer_rows(offers: list[dict], seen: dict) -> list[dict]:
    rows = []
    for o in offers:
        e = o.get("evaluation") if o.get("evaluation") and "error" not in o["evaluation"] else None
        s = seen.get(o["fingerprint"], {})
        first, last = s.get("first_seen", o.get("first_seen", "")), s.get("last_seen", "")
        rows.append({
            "fingerprint": o["fingerprint"], "JR": o.get("jr") or "", "Company": o["company"],
            "Title": o["title"], "Place": o.get("place", ""),
            "First seen": first, "First seen week": _week(first), "Last seen": last,
            "Days listed": (datetime.date.fromisoformat(last) - datetime.date.fromisoformat(first)).days + 1
            if first and last else None,
            "Model decision": e["decision"] if e else "not assessed",
            "Score": e["screening_probability"] if e else None,
            "Score band": _bucket(e["screening_probability"] if e else None),
            "Content match": e["content_match"] if e else None,
            "Language cost": (e["content_match"] - e["screening_probability"]) if e else None,
            "Location": e["location"]["verdict"] if e else "",
            "Language": e["language"]["level"] if e else "",
            "Posting language": e.get("posting_language", "") if e else "",
            "Blocking filter": (e.get("blocking_filter") or "none") if e else "",
            "Role family": e.get("role_family", "untagged") if e else "",
        })
    return rows


def tag_rows(offers: list[dict]) -> list[dict]:
    rows = []
    for o in offers:
        e = o.get("evaluation")
        if not e or "error" in e:
            continue
        for kind, key in (("Gap", "gap_tags"), ("Strength", "strength_tags")):
            for tag in e.get(key) or []:
                rows.append({"fingerprint": o["fingerprint"], "Company": o["company"], "Kind": kind, "Tag": tag,
                             "Model decision": e["decision"], "Score band": _bucket(e["screening_probability"])})
    return rows


def _near(a: str, b: str) -> bool:
    """Near-identical texts; a posting read without its text matches nothing by text."""
    return bool(a and b) and bin(int(a, 16) ^ int(b, 16)).count("1") <= NEAR


def _groups(rows: list[list]) -> list[list[list]]:
    """Postings of one company grouped when they share the title or a near-identical text."""
    groups: list[list[list]] = []
    for r in rows:
        fp, _, _, title_key, simhash = r[:5]
        hits = [g for g in groups if any(x[3] == title_key or _near(x[4], simhash) for x in g)]
        merged = [r] + [x for g in hits for x in g]
        groups = [g for g in groups if not any(g is h_ for h_ in hits)] + [merged]
    return groups


def lifetime_rows(presence: dict[str, list[list]]) -> list[dict]:
    """presence: date -> rows [fingerprint, company, title, title_key, simhash, kept, place]."""
    if not presence:
        return []
    days = sorted(presence)
    latest = days[-1]
    by_fp: dict[str, dict] = {}
    for day in days:
        for r in presence[day]:
            rec = by_fp.setdefault(r[0], {"row": r, "days": []})
            rec["days"].append(day)
    by_company: dict[str, list[list]] = {}
    for rec in by_fp.values():
        by_company.setdefault(rec["row"][1], []).append(rec["row"])
    out = []
    for company, rows in by_company.items():
        for g in _groups(rows):
            present = sorted({d for r in g for d in by_fp[r[0]]["days"]})
            first, last = present[0], present[-1]
            span = (datetime.date.fromisoformat(last) - datetime.date.fromisoformat(first)).days + 1
            out.append({
                "Company": company, "Title": g[0][2], "Relevant": "yes" if any(r[5] for r in g) else "no",
                "Place": g[0][6], "First seen": first, "Last seen": last, "Still open": "yes" if last == latest else "no",
                "Days present": len(present), "Span days": span,
                "Age band": "90+" if span >= 90 else "60-89" if span >= 60 else "30-59" if span >= 30 else "<30",
                "Versions": len(g), "Gaps in listing": span - len(present),
            })
    return out
