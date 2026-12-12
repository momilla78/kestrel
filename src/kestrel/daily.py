"""The daily run: what is new since yesterday, and the recap.

State, as JSON documents in the store:
  seen.json            fingerprint -> first/last seen, company, title, url
  sources.json         company -> consecutive error days and zero-posting days
  offers/<fp>.json     every new posting that passed the filter, with its text, JR id and
                       the model's assessment
  meta.json            next JR number
  presence/<date>.json every posting read that day (filtered or not): fingerprint, company, title,
                       title key, text SimHash, kept, place. Lifetime and reposts per company come
                       from these (README, "Statistics"); history cannot be rebuilt later
  runs/<date>.json     one per day; "posted": true makes a retried run a no-op

Every day a message leaves, empty or not: silence means the run did not happen. The full recap
leaves every RECAP_EVERY_DAYS days, or at once when a new offer is an Apply; on the
other days a one-line status, with any technical alert. Offers waiting go in meta.json ("recap_queue").

Local dry run, nothing posted:  python -m kestrel.daily --store /tmp/kestrel-state
"""
import argparse
import datetime
import os
import sys
from types import SimpleNamespace
from pathlib import Path

from . import profile
from .models import Posting
from .notify import escape, link
from .screen import PLACES, labels, screen
from .state import DirStore

TOP = 5
MUTE_DAYS = 2  # a source silent this many days in a row raises an alert
GUARD_S = 120  # stop assessing with less than this left before the Lambda timeout: the recap must go out
OUT_OF_TIME = "out of time in this run: assessed in the next one"
OVER_LIMIT = "over the per-run assessment limit: assessed in the next run"
MAX_EVALS = 40  # per run (~5 s each, Lambda timeout 15 min): bounds the Bedrock bill if a board suddenly lists hundreds of new postings
PARKED_EVERY_DAYS = 14  # companies marked Not yet are reported apart, every two weeks
RECAP_EVERY_DAYS = 3  # full recap every 3 days, or at once for a new Apply; a status line otherwise
# Optional: the consultation page (README, "Consultation page"). Without it the recap has no link.
PAGE_URL = os.environ.get("KESTREL_PAGE_URL", "")


def _update_sources(sources: dict, counts: dict) -> tuple[list[str], list[str]]:
    """New alerts (a source reaching MUTE_DAYS today) and sources still mute after that."""
    new_alerts, still = [], []
    for company, count in counts.items():
        rec = sources.setdefault(company, {"error_days": 0, "zero_days": 0, "max_seen": 0})
        if count is None:
            rec["error_days"] += 1
        else:
            rec["error_days"] = 0
            if count == 0 and rec["max_seen"] > 0:
                rec["zero_days"] += 1
            elif count > 0:
                rec["zero_days"] = 0
                rec["max_seen"] = max(rec["max_seen"], count)
        for kind, days in (("errors", rec["error_days"]), ("zero postings", rec["zero_days"])):
            if days == MUTE_DAYS:
                new_alerts.append(f"{company} ({kind} for {days} days)")
            elif days > MUTE_DAYS:
                still.append(f"{company} ({kind}, {days} days)")
    return new_alerts, still


def _cut(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def _line(p: Posting, where: str, republished: bool, jr: str, ev: dict | None) -> str:
    extra = " · reposted" if republished else ""
    mark = {"Apply": "🟢", "Consider": "🟡", "Discard": "🔴"}.get(ev.get("decision"), "⚪") if ev and "error" not in ev else "⚪"
    head = f"{mark} *{jr}*"
    if ev and "error" not in ev:
        head += f" · *{ev['screening_probability']}* {ev['decision']}"
    line = (f"{head} — *{escape(p.company)}* — {link(p.url, _cut(p.title, 110))} · "
            f"{escape(_cut(p.location, 60))} _({labels()[where]})_{extra}")
    if ev and "error" not in ev:
        b = ev["location"]
        quote = f" — “{escape(_cut(b['quote'], 160))}”" if b["quote"] else ""
        line += f"\n    Location: {b['verdict']}{quote}"
        if ev["language"]["level"] not in ("none", "basic", "intermediate", "a_plus"):
            line += f" · Language: {ev['language']['level'].replace('_', ' ')}"
        if ev.get("pay_out_of_scale"):
            line += " · salary probably not worth it"
    elif ev:
        line += "\n    " + {OUT_OF_TIME: "assessed in the next run (out of time)",
                           OVER_LIMIT: "assessed in the next run (limit reached)"}.get(ev.get("error"), "assessment failed")
    return line


def _rank(item) -> tuple:
    """Best first: assessed and not discarded by score, then not assessed, then discarded."""
    p, s, ev = item
    if ev and "error" not in ev:
        if ev["decision"] == "Discard":
            return (2, 0, PLACES.index(s.place))
        return (0, -ev["screening_probability"], PLACES.index(s.place))
    return (1, 0, PLACES.index(s.place))


def _days_since(day: str, today: str) -> int:
    return (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(day)).days


def _parked_digest(store, fps: list[str], parked: frozenset, since: str, today: str) -> str:
    """The separate summary for companies marked Not yet. Sent even when empty: silence means broken."""
    records = [r for r in (store.load(f"offers/{fp}.json") for fp in fps) if r]
    items = [(Posting(**{k: r[k] for k in Posting.__dataclass_fields__}),
              SimpleNamespace(place=r.get("place", "unclear")), r.get("evaluation"), r.get("jr")) for r in records]
    items.sort(key=lambda it: _rank(it[:3]))
    shown = [it for it in items if _rank(it[:3])[0] < 2][:TOP]
    dropped = sum(1 for _, _, ev, _ in items if ev and "error" not in ev and ev["decision"] == "Discard")
    lines = [f"⏳ *Kestrel · Not yet · {since} to {today}*",
             f"{len(parked)} parked companies · {len(items)} new relevant postings · {dropped} discarded by the model"]
    lines += [_line(p, s.place, False, jr, ev) for p, s, ev, jr in shown]
    if items and not shown:
        lines.append("Nothing worth a look this time.")
    if PAGE_URL:
        lines.append("📝 " + link(PAGE_URL, "Open the Kestrel page"))
    return "\n".join(lines)


def run(store, postings: list[Posting], errors: list[str], counts: dict, today: str, post,
        evaluator=None, time_left=None, parked: frozenset = frozenset()) -> str:
    """evaluator(posting) -> assessment dict ({"error": ...} on failure); None = no model.
    time_left() -> seconds before the timeout; None = no guard. Postings left unassessed for lack
    of time wait in meta.json ("pending_evals") and are assessed first in the next run."""
    if (store.load(f"runs/{today}.json") or {}).get("posted"):
        return "already posted today"

    seen: dict = store.load("seen.json") or {}
    sources: dict = store.load("sources.json") or {}
    first_run = not seen
    known_titles = {r["title_key"] for r in seen.values()}

    screened = [(p, screen(p)) for p in postings]
    kept = [(p, s) for p, s in screened if s.keep]
    new = [(p, s) for p, s in kept if p.fingerprint not in seen]
    new.sort(key=lambda ps: ps[0].published, reverse=True)  # newest first...
    new.sort(key=lambda ps: PLACES.index(ps[1].place))  # ...within each place, best place first (stable)

    meta = store.load("meta.json") or {"jr_next": 1}
    items, usage = [], {}
    has_time = lambda: time_left is None or time_left() > GUARD_S  # noqa: E731
    calls, late = 0, 0
    pending = list(meta.get("pending_evals") or [])
    for fp in list(pending):
        if not evaluator or calls >= MAX_EVALS or not has_time():
            break
        rec = store.load(f"offers/{fp}.json")
        pending.remove(fp)
        if not rec:
            continue
        ev = evaluator(Posting(**{k: rec[k] for k in Posting.__dataclass_fields__}))
        calls, late = calls + 1, late + 1
        for k, v in (ev.get("usage") or {}).items():
            usage[k] = usage.get(k, 0) + v
        store.save(f"offers/{fp}.json", rec | {"evaluation": ev})
    for i, (p, s) in enumerate(new):
        # The baseline day records what already exists: no JR number, no model call.
        jr = None if first_run else f"JR-{meta['jr_next']:04d}"
        if jr:
            meta["jr_next"] += 1
        ev = None
        if evaluator and not first_run:
            if calls >= MAX_EVALS:
                ev = {"error": OVER_LIMIT}
                pending.append(p.fingerprint)
            elif not has_time():
                ev = {"error": OUT_OF_TIME}
                pending.append(p.fingerprint)
            else:
                ev, calls = evaluator(p), calls + 1
            for k, v in (ev.get("usage") or {}).items():
                usage[k] = usage.get(k, 0) + v
        store.save(f"offers/{p.fingerprint}.json",
                   p.to_dict() | {"jr": jr, "place": s.place, "first_seen": today, "evaluation": ev})
        items.append((p, s, ev, jr))
    # Companies marked Not yet: read and assessed like the others, but kept out of the recap.
    parked_new = [p.fingerprint for p, _, _, jr in items if jr and p.company in parked]
    new = [(p, s) for p, s in new if p.company not in parked]
    items = [it for it in items if it[0].company not in parked]
    # Offers found since the last full recap join today's in the next one.
    queue = [fp for fp in meta.get("recap_queue") or [] if fp not in {p.fingerprint for p, _ in new}]
    queued = []
    for fp in queue:
        rec = store.load(f"offers/{fp}.json")
        if rec and rec["company"] not in parked:
            queued.append((Posting(**{k: rec[k] for k in Posting.__dataclass_fields__}),
                           SimpleNamespace(place=rec.get("place", "unclear")), rec.get("evaluation"), rec.get("jr")))
    fresh_apply = any(ev and "error" not in ev and ev["decision"] == "Apply" for _, _, ev, _ in items)
    last = meta.get("last_recap")
    due = (first_run or not last or fresh_apply
           or (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(last)).days >= RECAP_EVERY_DAYS)
    today_items = items
    items = queued + items if due else items
    items.sort(key=lambda it: _rank(it[:3]))

    new_alerts, still_mute = _update_sources(sources, counts)
    read = sum(1 for c in counts.values() if c is not None)

    n_new = 0 if first_run else len(new) + (len(queued) if due else 0)
    worth = sum(1 for _, _, ev, _ in items if ev and "error" not in ev and ev["decision"] != "Discard")
    status = ("⚠️" if errors else "🆕" if worth or (n_new and not evaluator) else "🔍" if n_new else "💤")
    lines = [f"{status} *Kestrel · {today}*" + (f" · since {last}" if due and last and queued else "")]
    if first_run:
        lines.append(f"First read: {len(kept)} relevant postings recorded as already seen. "
                     "From tomorrow only new ones are listed.")
    lines.append(f"📥 {len(postings):,} postings read · 🎯 {len(kept)} relevant · 🆕 {n_new} new")
    lines.append(f"{'⚠️' if errors else '✅'} {read}/{len(counts)} sources read"
                 + (f" · {len(errors)} with errors" if errors else ""))
    if not first_run and not n_new:
        lines.append("💤 Nothing new since the last run.")
    if not first_run:
        shown = [it for it in items if _rank(it[:3])[0] < 2][:TOP]
        lines += [_line(p, s.place, p.title_key in known_titles, jr, ev) for p, s, ev, jr in shown]
        rest = [it for it in items if it not in shown]
        above = sum(1 for _, _, ev, _ in rest if ev and "error" not in ev
                    and ev["decision"] != "Discard" and ev["screening_probability"] >= profile.load().consider)
        unassessed = sum(1 for _, _, ev, _ in rest if not ev or "error" in ev)
        dropped = sum(1 for _, _, ev, _ in items if ev and "error" not in ev and ev["decision"] == "Discard")
        tail = []
        if above:
            tail.append(f"➕ {above} more above threshold")
        if unassessed:
            tail.append(f"⏳ {unassessed} not assessed")
        if late:
            tail.append(f"🕗 {late} from an earlier run assessed now (on the page)")
        if dropped:
            tail.append(f"🗑️ {dropped} discarded by the model")
        if tail:
            lines.append(" · ".join(tail))
    if new_alerts:
        lines.append("⚠️ Silent source: " + ", ".join(escape(a) for a in new_alerts))
    if still_mute:
        lines.append("🔇 Still silent: " + ", ".join(escape(a) for a in still_mute))
    if PAGE_URL:
        lines.append("📝 " + link(PAGE_URL, "Label offers on the Kestrel page"))
    if not due:  # a status line: proof the run happened, plus any technical alert
        worth_today = sum(1 for _, _, ev, _ in today_items if ev and "error" not in ev and ev["decision"] != "Discard")
        nxt = datetime.date.fromisoformat(last) + datetime.timedelta(days=RECAP_EVERY_DAYS)
        waiting = len(queue) + len(new)
        lines = [f"{'⚠️' if errors else '✅'} *Kestrel · {today}* · run ok · 📥 {len(postings):,} read · "
                 f"🆕 {len(new)} new ({worth_today} worth a look) · {waiting} waiting for the recap of {nxt.isoformat()}"]
        if errors:
            lines.append(f"⚠️ {read}/{len(counts)} sources read · {len(errors)} with errors")
        if new_alerts:
            lines.append("⚠️ Silent source: " + ", ".join(escape(a) for a in new_alerts))
        if still_mute:
            lines.append("🔇 Still silent: " + ", ".join(escape(a) for a in still_mute))
    text = "\n".join(lines)

    post(text)  # raises on failure: state is then left as it was, and a retry recomputes the same

    for p, s in kept:
        rec = seen.get(p.fingerprint) or {"first_seen": today, "company": p.company, "title": p.title,
                                          "url": p.url, "title_key": p.title_key}
        rec["last_seen"] = today
        seen[p.fingerprint] = rec
    store.save("seen.json", seen)
    store.save(f"presence/{today}.json", {"postings": [
        [p.fingerprint, p.company, p.title, p.title_key, p.simhash, s.keep, s.place] for p, s in screened]})
    if due:
        meta["last_recap"] = today
        meta.pop("recap_queue", None)
    else:
        meta["recap_queue"] = queue + [p.fingerprint for p, _ in new]
    parked_queue = list(meta.get("parked_queue") or []) + parked_new
    if parked:
        meta.setdefault("last_parked_digest", today)  # the first summary leaves two weeks from now
    if parked_queue:
        meta["parked_queue"] = parked_queue
    if pending:
        meta["pending_evals"] = pending
    else:
        meta.pop("pending_evals", None)
    store.save("meta.json", meta)
    store.save("sources.json", sources)
    store.save(f"runs/{today}.json", {"posted": True, "new": len(new), "kept": len(kept),
                                      "read": read, "errors": errors, "tokens": usage})
    since = meta.get("last_parked_digest")
    if parked and since and _days_since(since, today) >= PARKED_EVERY_DAYS:
        post(_parked_digest(store, meta.get("parked_queue") or [], parked, since, today))
        meta["last_parked_digest"] = today  # after posting: a failed summary leaves again tomorrow
        meta.pop("parked_queue", None)
        store.save("meta.json", meta)
    return text


def main() -> int:
    from .fetch import REGISTER, fetch_all

    ap = argparse.ArgumentParser(description="Daily run, locally: prints the recap, posts nothing.")
    ap.add_argument("--store", type=Path, required=True, help="directory for the state (outside the repo)")
    args = ap.parse_args()
    postings, errors, counts = fetch_all(REGISTER)
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    print(run(DirStore(args.store), postings, errors, counts, today, post=lambda text: None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
