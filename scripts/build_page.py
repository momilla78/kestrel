"""Build the consultation page from offers on S3 (scripts/offers.py) or from the offline demo.

The page is a single HTML file. Published as a claude.ai artifact, it keeps your Yes/No labels and
your company decisions in the artifact's own database (README, "Consultation page"); opened
anywhere else it is read only. The company sections come from the register (companies.yaml) and,
optionally, from the candidates of the research rounds (candidates.yaml, docs/discovery.md).

Usage: python scripts/build_page.py --offers offers.json [--history history.json] [--runs runs.json]
                                    [--register companies.yaml] [--candidates candidates.yaml] <output.html>
"""
import argparse
import collections
import datetime
import json
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from kestrel import profile  # noqa: E402
from kestrel.fetch import REGISTER  # noqa: E402
from kestrel.screen import OUT_OF_REACH, labels as place_labels  # noqa: E402
from kestrel.stats import lifetime_rows, offer_rows, tag_rows  # noqa: E402

TEMPLATE = pathlib.Path(__file__).parent / "page" / "template.html"
# What the page shows of an offer: never the posting text, never token usage.
OFFER_FIELDS = ("fingerprint", "jr", "company", "title", "location", "url", "place", "first_seen", "published")
EVAL_FIELDS = ("decision", "screening_probability", "content_match", "location", "language", "office", "strengths",
               "internal_gaps", "summary", "checks", "pay_out_of_scale", "role_family", "gap_tags",
               "strength_tags")


def _offers(path: pathlib.Path) -> list[dict]:
    rows = []
    for i, r in enumerate(json.loads(path.read_text(encoding="utf-8"))):
        if not re.fullmatch(r"[0-9a-f]{16}", r.get("fingerprint", "")):
            sys.exit(f"offer {i} ({r.get('company', '?')}): bad fingerprint")
        ev = r.get("evaluation") or {}
        if r.get("place") in OUT_OF_REACH or (ev.get("location") or {}).get("verdict") == "no":
            continue  # no relocation: never offered for labelling, still counted in Stats
        o = {k: r.get(k) or "" for k in OFFER_FIELDS}
        if not str(o["url"]).startswith("https://"):  # the link comes from the ATS feed: title without a link
            o["url"] = ""
        o["place_label"] = place_labels().get(o["place"], o["place"])
        ev = r.get("evaluation")
        o["queued"] = "next run" in str((ev or {}).get("error", "")) or (ev or {}).get("error", "").startswith("out of time")
        assessed = ev and "error" not in ev and str(r.get("text") or "x").strip()  # no text, no judgement
        o["evaluation"] = {k: ev[k] for k in EVAL_FIELDS if k in ev} if assessed else None
        rows.append(o)
    # Best first: assessed by score, then not assessed; newest first within the same score.
    rows.sort(key=lambda o: o["first_seen"], reverse=True)
    rows.sort(key=lambda o: -(o["evaluation"] or {}).get("screening_probability", -1))
    rows.sort(key=lambda o: (o["evaluation"] or {}).get("decision") == "Discard")  # discarded last
    return rows


# USD per 1M tokens of the model in use, for the cost charts: set them to your model's public Bedrock
# price. The defaults are only an example.
PRICE = {"input": float(os.environ.get("KESTREL_PRICE_IN", "1.0")),
         "output": float(os.environ.get("KESTREL_PRICE_OUT", "5.0"))}


def _run_row(day: str, run: dict, presence: dict) -> dict:
    """One daily run for the System section: volumes, errors, duration, memory, model tokens and cost."""
    tokens = run.get("tokens") or {}
    cost = (tokens.get("input", 0) * PRICE["input"] + tokens.get("output", 0) * PRICE["output"]) / 1e6
    return {"day": day, "companies": run.get("read"), "postings": len(presence[day]) if day in presence else None,
            "relevant": run.get("kept"), "new": run.get("new"), "errors": run.get("errors") or [],
            "posted": run.get("posted"), "lambda": run.get("lambda"), "tokens": tokens or None,
            "cost": round(cost, 4) if tokens else None}


POINTS = {"strong": 3, "medium": 2, "weak": 1}
CANDIDATE_TEXT = ("website", "area", "summary", "why", "risk", "ats", "board")


def _https(url) -> str:
    return url if isinstance(url, str) and url.startswith("https://") else ""


def rate(rating: dict | None, prof) -> dict:
    """A company's class from the profile's criteria, scored in code (strong 3, medium 2, weak 1):
    Priority (A), Monitor (B), Low (C); not rated (U) when a criterion is missing."""
    keys = [k for k, _ in prof.company_criteria]
    if not keys or not rating or any((rating.get(k) or {}).get("level") not in POINTS for k in keys):
        return {"tier": "U"}
    score = sum(POINTS[rating[k]["level"]] for k in keys)
    tier = "A" if score >= prof.priority_score else "B" if score >= prof.monitor_score else "C"
    return {"tier": tier, "score": score, "max": 3 * len(keys),
            "rating": {k: {"level": rating[k]["level"], "evidence": str(rating[k].get("evidence") or ""),
                           "src": _https(rating[k].get("src"))} for k in keys}
            | {"rated": str(rating.get("rated") or ""), "how": str(rating.get("how") or "")}}


def _candidate_row(i: int, c, prof) -> dict:
    """A research candidate as the page shows it: text fields, class, and only https links."""
    if not isinstance(c, dict) or not c.get("name"):
        sys.exit(f"candidate {i}: missing name")
    row = {"name": str(c["name"])} | {k: str(c.get(k) or "") for k in CANDIDATE_TEXT}
    row |= rate(c.get("rating"), prof)
    screen = c.get("screen") or {}
    if screen.get("verdict"):
        row["screen"] = {"verdict": str(screen["verdict"]), "how": str(screen.get("how") or ""),
                         "evidence": str(screen.get("evidence") or ""), "url": _https(screen.get("url"))}
    manual = c.get("manual") or {}
    if _https(manual.get("careers")):
        row["manual"] = {"careers": manual["careers"], "why_not": str(manual.get("why_not") or "")}
    return row


def _apply_register(row: dict, c: dict) -> None:
    """The register is the truth: the decision, and approved but not readable."""
    row["decision"] = c.get("status", "")
    row["blocked"] = c.get("ats") in ("blocked", "manual")
    if c.get("ats") == "manual" and "manual" not in row:
        row["manual"] = {"careers": "", "why_not": str(c.get("reason") or "no public job feed")}


def companies_data(register: list[dict], candidates: list[dict], prof) -> tuple[list[dict], list[dict]]:
    """Every company the page knows: the research candidates, rated, joined with the register,
    which holds the decision taken so far. Returns the rows and the parked (not yet) companies."""
    rows = [_candidate_row(i, c, prof) for i, c in enumerate(candidates)]
    seen = {row["name"] for row in rows}
    for c in register:  # listed without a research round: shown, not rated
        if c["name"] not in seen:
            rows.append({"name": c["name"], "why": str(c.get("reason") or ""), "ats": str(c.get("ats") or ""),
                         "board": str(c.get("ats_slug") or ""), "tier": "U"})
    entry = {c["name"]: c for c in register}
    for row in rows:
        _apply_register(row, entry.get(row["name"], {}))
    rows.sort(key=lambda r: (r["tier"] == "U", -r.get("score", 0), r["name"].lower()))
    parked = [{"company": c["name"], "note": str(c["not_yet"])}
              for c in register if c.get("not_yet") and c.get("status") == "✅"]
    return rows, parked


def _script_json(value) -> str:
    # The JSON lands inside a <script>: "</" would close it early.
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--offers", type=pathlib.Path, required=True, help="output of scripts/offers.py pull")
    ap.add_argument("--history", type=pathlib.Path, help="output of scripts/offers.py pull-history")
    ap.add_argument("--runs", type=pathlib.Path, help="output of scripts/offers.py pull-runs")
    ap.add_argument("--register", type=pathlib.Path, default=REGISTER, help="companies.yaml")
    ap.add_argument("--candidates", type=pathlib.Path, default=profile.directory() / "candidates.yaml",
                    help="candidates of the research rounds (optional file)")
    ap.add_argument("output", type=pathlib.Path, help="the .html to write")
    args = ap.parse_args()
    build(args.offers, args.history, args.runs, args.register, args.output, args.candidates)


def _yaml_list(path: pathlib.Path, key: str) -> list:
    import yaml

    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get(key) or []


def _json(path: pathlib.Path | None, default):
    return json.loads(path.read_text(encoding="utf-8")) if path else default


def _stats(raw: list[dict], history: dict) -> dict:
    """The Stats section, with place labels as on the offers section."""
    names = place_labels()
    for r in raw:
        r["place"] = names.get(r.get("place", ""), r.get("place", ""))
    stats = {"offers": offer_rows(raw, history["seen"]), "tags": tag_rows(raw),
             "lifetime": lifetime_rows(history["presence"]),
             "read_latest": len(history["presence"][max(history["presence"])]) if history["presence"] else None,
             "days": len(history["presence"])}
    for row in stats["lifetime"]:
        row["Place"] = names.get(row["Place"], row["Place"])
    return stats


def _system(runs: dict, presence: dict, companies: list[dict]) -> dict:
    """The System section: one row per daily run, the readers in use, the price behind the costs."""
    return {"runs": [_run_row(day, r, presence) for day, r in sorted(runs.items())],
            "readers": dict(collections.Counter(c["ats"] for c in companies if c.get("status") == "✅")),
            "price": PRICE}


def _render(sections: dict) -> str:
    html = TEMPLATE.read_text(encoding="utf-8")
    for placeholder, value in sections.items():
        html = html.replace(placeholder, _script_json(value))
    return html.replace("__DATE__", datetime.date.today().isoformat())


def build(offers_path: pathlib.Path, history_path: pathlib.Path | None, runs_path: pathlib.Path | None,
          register: pathlib.Path, output: pathlib.Path, candidates_path: pathlib.Path | None = None) -> None:
    companies = _yaml_list(register, "companies")
    candidates = _yaml_list(candidates_path, "candidates") if candidates_path and candidates_path.exists() else []
    prof = profile.load()
    data, parked = companies_data(companies, candidates, prof)
    offers = _offers(offers_path)
    history = _json(history_path, {"seen": {}, "presence": {}})
    stats = _stats(_json(offers_path, []), history)
    output.write_text(_render({
        "__COMPANIES__": data,
        "__PARKED__": parked,
        "__PROFILE__": {"criteria": dict(prof.company_criteria), "language": prof.language, "home": prof.home_label},
        "__OFFERS__": offers,
        "__STATS__": stats,
        "__SYSTEM__": _system(_json(runs_path, {}), history["presence"], companies),
    }), encoding="utf-8")
    print(f"{len(data)} companies, {len(offers)} offers, {stats['days']} days of presence -> {output}")


if __name__ == "__main__":
    main()
