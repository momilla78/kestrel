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
MAX_TRIES = 3  # model calls for one posting, when they fail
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
    mark = {"Apply": "🟢", "Consider": "🟡", "Discard": "🔴"}.get(ev.get("decision") or "", "⚪") if ev and "error" not in ev else "⚪"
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
                           OVER_LIMIT: "assessed in the next run (limit reached)"}.get(ev.get("error") or "", "assessment failed")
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


def _ok(ev) -> bool:
    """An assessment the model actually gave: present and not an error."""
    return bool(ev) and "error" not in ev


def _worth(ev) -> bool:
    return _ok(ev) and ev["decision"] != "Discard"


def _from_record(rec: dict) -> Posting:
    return Posting(**{k: rec[k] for k in Posting.__dataclass_fields__})


class _Assessor:
    """The model calls of one run: at most MAX_EVALS, none with less than GUARD_S seconds left,
    and the token usage summed over all of them."""

    def __init__(self, evaluator, time_left):
        self.evaluator, self.time_left = evaluator, time_left
        self.calls, self.usage = 0, {}

    def deferred(self) -> str | None:
        """Why the next posting must wait for the next run, or None when it can be assessed now."""
        if self.calls >= MAX_EVALS:
            return OVER_LIMIT
        if self.time_left is not None and self.time_left() <= GUARD_S:
            return OUT_OF_TIME
        return None

    def assess(self, p: Posting) -> dict:
        self.calls += 1
        return self.evaluator(p)

    def count(self, ev: dict) -> None:
        for k, v in (ev.get("usage") or {}).items():
            self.usage[k] = self.usage.get(k, 0) + v


def _screen_all(postings: list[Posting], seen: dict) -> tuple[list, list, list]:
    """(every posting with its screening, the relevant ones, the relevant ones not seen before).
    New ones are ordered newest first, then by place, best first (the second sort is stable)."""
    screened = [(p, screen(p)) for p in postings]
    kept = [(p, s) for p, s in screened if s.keep]
    new = [(p, s) for p, s in kept if p.fingerprint not in seen]
    new.sort(key=lambda ps: ps[0].published, reverse=True)
    new.sort(key=lambda ps: PLACES.index(ps[1].place))
    return screened, kept, new


def _try_again(ev: dict, tries: int) -> bool:
    """A failed call goes back in the queue, MAX_TRIES times at most; a posting without text never."""
    return "error" in ev and ev["error"] != "no posting text" and tries < MAX_TRIES


def _assess_pending(store, pending: list[str], assessor: _Assessor) -> list:
    """Postings an earlier run left unassessed go first; returns the items assessed now."""
    late = []
    for fp in list(pending):
        if not assessor.evaluator or assessor.deferred():
            break
        rec = store.load(f"offers/{fp}.json")
        pending.remove(fp)
        if not rec:
            continue
        ev, tries = assessor.assess(_from_record(rec)), rec.get("tries", 0) + 1
        assessor.count(ev)
        if _try_again(ev, tries):
            pending.append(fp)
        store.save(f"offers/{fp}.json", rec | {"evaluation": ev, "tries": tries})
        late.append((_from_record(rec), SimpleNamespace(place=rec.get("place", "unclear")), ev, rec.get("jr")))
    return late


def _record_new(store, new: list, meta: dict, first_run: bool, assessor: _Assessor,
                pending: list[str], today: str) -> list:
    """Each new relevant posting gets a JR number, an assessment or a place in the queue, and its
    record in offers/. The baseline day records what already exists: no JR number, no model call."""
    items = []
    for p, s in new:
        done = None if first_run else store.load(f"offers/{p.fingerprint}.json")
        if done and done.get("jr") and _ok(done.get("evaluation")):
            # An earlier run stopped after assessing it: nothing is paid twice. meta.json was not
            # saved either, so its number must not be given to another posting.
            meta["jr_next"] = max(meta["jr_next"], int(done["jr"][3:]) + 1)
            items.append((p, s, done["evaluation"], done["jr"]))
            continue
        jr = None if first_run else f"JR-{meta['jr_next']:04d}"
        if jr:
            meta["jr_next"] += 1
        ev, tries = None, 0
        if assessor.evaluator and not first_run:
            reason = assessor.deferred()
            if reason:
                ev = {"error": reason}
                pending.append(p.fingerprint)
            else:
                ev, tries = assessor.assess(p), 1
                if _try_again(ev, tries):
                    pending.append(p.fingerprint)
            assessor.count(ev)
        store.save(f"offers/{p.fingerprint}.json",
                   p.to_dict() | {"jr": jr, "place": s.place, "first_seen": today, "evaluation": ev, "tries": tries})
        items.append((p, s, ev, jr))
    return items


def _set_parked_apart(parked: frozenset, new: list, items: list) -> tuple[list[str], list, list]:
    """Companies marked Not yet are read and assessed like the others, but kept out of the recap:
    (their new JR fingerprints, new without them, items without them)."""
    parked_new = [p.fingerprint for p, _, _, jr in items if jr and p.company in parked]
    return (parked_new, [(p, s) for p, s in new if p.company not in parked],
            [it for it in items if it[0].company not in parked])


def _waiting(store, meta: dict, new: list, parked: frozenset) -> tuple[list[str], list]:
    """Offers found since the last full recap, which join today's in the next one:
    (their fingerprints, without today's; the items still to show, without parked companies)."""
    today_fps = {p.fingerprint for p, _ in new}
    queue = [fp for fp in meta.get("recap_queue") or [] if fp not in today_fps]
    queued = []
    for fp in queue:
        rec = store.load(f"offers/{fp}.json")
        if rec and rec["company"] not in parked:
            queued.append((_from_record(rec), SimpleNamespace(place=rec.get("place", "unclear")),
                           rec.get("evaluation"), rec.get("jr")))
    return queue, queued


def _recap_due(meta: dict, first_run: bool, items: list, today: str) -> bool:
    """A full recap every RECAP_EVERY_DAYS days, or at once for a new Apply."""
    last = meta.get("last_recap")
    fresh_apply = any(_ok(ev) and ev["decision"] == "Apply" for _, _, ev, _ in items)
    return first_run or not last or fresh_apply or _days_since(last, today) >= RECAP_EVERY_DAYS


def _alerts(r: SimpleNamespace) -> list[str]:
    lines = []
    if r.new_alerts:
        lines.append("⚠️ Silent source: " + ", ".join(escape(a) for a in r.new_alerts))
    if r.still_mute:
        lines.append("🔇 Still silent: " + ", ".join(escape(a) for a in r.still_mute))
    return lines


def _offer_lines(r: SimpleNamespace) -> list[str]:
    """The best offers, then one line counting the rest."""
    lines = [] if r.n_new else ["💤 Nothing new since the last run."]
    shown = [it for it in r.items if _rank(it[:3])[0] < 2][:TOP]
    lines += [_line(p, s.place, bool(r.known_titles.get(p.title_key, set()) - {p.fingerprint}), jr, ev) for p, s, ev, jr in shown]
    rest = [it for it in r.items if it not in shown]
    above = sum(1 for _, _, ev, _ in rest if _worth(ev) and ev["screening_probability"] >= profile.load().consider)
    unassessed = sum(1 for _, _, ev, _ in rest if not _ok(ev))
    dropped = sum(1 for _, _, ev, _ in r.items if _ok(ev) and ev["decision"] == "Discard")
    tail = [text for n, text in ((above, f"➕ {above} more above threshold"),
                                 (unassessed, f"⏳ {unassessed} not assessed"),
                                 (r.late, f"🕗 {r.late} from an earlier run assessed now (on the page)"),
                                 (dropped, f"🗑️ {dropped} discarded by the model")) if n]
    return lines + ([" · ".join(tail)] if tail else [])


def _full_recap(r: SimpleNamespace) -> list[str]:
    worth = sum(1 for _, _, ev, _ in r.items if _worth(ev))
    status = "⚠️" if r.errors else "🆕" if worth or (r.n_new and not r.evaluator) else "🔍" if r.n_new else "💤"
    lines = [f"{status} *Kestrel · {r.today}*" + (f" · since {r.last}" if r.last and r.queued else "")]
    if r.first_run:
        lines.append(f"First read: {r.kept} relevant postings recorded as already seen. "
                     "From tomorrow only new ones are listed.")
    lines.append(f"📥 {r.read_total:,} postings read · 🎯 {r.kept} relevant · 🆕 {r.n_new} new")
    lines.append(f"{'⚠️' if r.errors else '✅'} {r.read}/{r.sources} sources read"
                 + (f" · {len(r.errors)} with errors" if r.errors else ""))
    if not r.first_run:
        lines += _offer_lines(r)
    lines += _alerts(r)
    if PAGE_URL:
        lines.append("📝 " + link(PAGE_URL, "Label offers on the Kestrel page"))
    return lines


def _status_line(r: SimpleNamespace) -> list[str]:
    """Between two recaps: proof the run happened, plus any technical alert."""
    worth_today = sum(1 for _, _, ev, _ in r.today_items if _worth(ev))
    nxt = datetime.date.fromisoformat(r.last) + datetime.timedelta(days=RECAP_EVERY_DAYS)
    lines = [f"{'⚠️' if r.errors else '✅'} *Kestrel · {r.today}* · run ok · 📥 {r.read_total:,} read · "
             f"🆕 {r.n_today} new ({worth_today} worth a look) · {r.waiting} waiting for the recap of {nxt.isoformat()}"]
    if r.errors:
        lines.append(f"⚠️ {r.read}/{r.sources} sources read · {len(r.errors)} with errors")
    if r.failed:
        lines.append(f"⏳ {r.failed} assessments failed: tried again in the next runs, {MAX_TRIES} times at most")
    return lines + _alerts(r)


def _save_seen(store, seen: dict, kept: list, screened: list, today: str) -> None:
    for p, _ in kept:
        rec = seen.get(p.fingerprint) or {"first_seen": today, "company": p.company, "title": p.title,
                                          "url": p.url, "title_key": p.title_key}
        rec["last_seen"] = today
        seen[p.fingerprint] = rec
    store.save("seen.json", seen)
    store.save(f"presence/{today}.json", {"postings": [
        [p.fingerprint, p.company, p.title, p.title_key, p.simhash, s.keep, s.place] for p, s in screened]})


def _update_meta(meta: dict, due: bool, queue: list[str], new: list, parked: frozenset,
                 parked_new: list[str], pending: list[str], today: str) -> None:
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


def _maybe_parked_digest(store, meta: dict, parked: frozenset, today: str, post) -> None:
    """The Not yet summary, every PARKED_EVERY_DAYS days."""
    since = meta.get("last_parked_digest")
    if parked and since and _days_since(since, today) >= PARKED_EVERY_DAYS:
        post(_parked_digest(store, meta.get("parked_queue") or [], parked, since, today))
        meta["last_parked_digest"] = today  # after posting: a failed summary leaves again tomorrow
        meta.pop("parked_queue", None)
        store.save("meta.json", meta)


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
    screened, kept, new = _screen_all(postings, seen)

    meta = store.load("meta.json") or {"jr_next": 1}
    assessor = _Assessor(evaluator, time_left)
    pending = list(meta.get("pending_evals") or [])
    late = _assess_pending(store, pending, assessor)
    items = _record_new(store, new, meta, first_run, assessor, pending, today)

    parked_new, new, items = _set_parked_apart(parked, new, items)
    # Assessed late: they were not in any recap with their score, so they join the next one.
    late_items = [it for it in late if _worth(it[2]) and it[0].company not in parked]
    waiting = list(meta.get("recap_queue") or [])
    meta["recap_queue"] = waiting + [it[0].fingerprint for it in late_items if it[0].fingerprint not in waiting]
    queue, queued = _waiting(store, meta, new, parked)
    shown = {it[0].fingerprint for it in queued}
    parked_new += [fp for fp in queue if fp not in shown]  # parked while waiting: the Not yet summary has them
    queue = [fp for fp in queue if fp in shown]
    due = _recap_due(meta, first_run, items + late_items, today)
    shown_queued = queued if due else []
    new_alerts, still_mute = _update_sources(sources, counts)
    known_titles: dict[str, set[str]] = {}  # title -> its postings: "reposted" means another posting had it
    for fp, rec in seen.items():
        known_titles.setdefault(rec["title_key"], set()).add(fp)
    r = SimpleNamespace(
        today=today, errors=errors, evaluator=evaluator, first_run=first_run, late=len(late),
        failed=sum(1 for it in late + items if it[2] and "error" in it[2] and it[2]["error"] not in (OUT_OF_TIME, OVER_LIMIT)),
        items=sorted(shown_queued + items, key=lambda it: _rank(it[:3])), today_items=items,
        queued=shown_queued, last=meta.get("last_recap"), kept=len(kept), read_total=len(postings),
        read=sum(1 for c in counts.values() if c is not None), sources=len(counts),
        n_new=0 if first_run else len(new) + len(shown_queued), n_today=len(new),
        waiting=len(queue) + len(new), known_titles=known_titles,
        new_alerts=new_alerts, still_mute=still_mute)
    text = "\n".join(_full_recap(r) if due else _status_line(r))

    post(text)  # raises on failure: state is then left as it was, and a retry recomputes the same

    _save_seen(store, seen, kept, screened, today)
    _update_meta(meta, due, queue, new, parked, parked_new, pending, today)
    store.save("meta.json", meta)
    store.save("sources.json", sources)
    store.save(f"runs/{today}.json", {"posted": True, "new": len(new), "kept": len(kept),
                                      "read": r.read, "errors": errors, "tokens": assessor.usage})
    _maybe_parked_digest(store, meta, parked, today, post)
    return text


def main() -> int:
    from .fetch import REGISTER, fetch_all

    ap = argparse.ArgumentParser(description="Daily run, locally: prints the recap, posts nothing.")
    ap.add_argument("--store", type=Path, required=True, help="directory for the state (outside the repo)")
    args = ap.parse_args()
    postings, errors, counts = fetch_all(REGISTER)
    today = datetime.datetime.now(datetime.UTC).date().isoformat()
    print(run(DirStore(args.store), postings, errors, counts, today, post=lambda text: None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
