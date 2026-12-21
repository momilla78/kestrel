"""Offline demo: the whole funnel on recorded data. No network, no AWS, no model calls.

  python -m kestrel.demo [--page demo.html] [--keep <dir>]

It reads the sample profile (examples/), two days of synthetic postings and recorded model
answers (examples/demo/), and runs the real code on them: dedupe, the filter in code, the
assessment checks (quotes, language rules, thresholds) and the daily recap. Day 1 is the
baseline, as on a first deployment; day 2 brings the new postings. With --page it also builds
the consultation page from the result.
"""
import argparse
import importlib.util
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from . import evaluate
from .models import Posting, dedupe
from .screen import labels, screen
from .state import DirStore

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "examples" / "demo"
DAY1, DAY2 = "2026-12-01", "2026-12-02"
MODEL = "eu.anthropic.demo"  # never called: the client below answers from the recordings


class RecordedClient:
    """Stands in for the Anthropic client: answers from examples/demo/answers.json."""

    def __init__(self, answers: dict):
        self.answers, self.messages = answers, self

    def create(self, **kw):
        user = kw["messages"][0]["content"].removeprefix("<posting>\n")
        company = user.split("\n", 1)[0].removeprefix("Company: ")
        title = user.split("\n", 2)[1].removeprefix("Title: ")
        answer = self.answers[f"{company}|{title}"]
        usage = SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)
        return SimpleNamespace(stop_reason="end_turn", usage=usage,
                               content=[SimpleNamespace(type="text", text=json.dumps(answer))])


def _postings(rows: list[dict]) -> list[Posting]:
    return [Posting(**{k: r[k] for k in Posting.__dataclass_fields__}) for r in rows]


def _run_day(store, day: str, postings: list[Posting], evaluator, out: list[str]) -> str:
    from .daily import run

    unique = dedupe(postings)
    counts = Counter(p.company for p in unique)
    return run(store, unique, [], dict(counts), day, post=out.append, evaluator=evaluator)


def funnel(postings: list[Posting], offers: list[dict]) -> list[str]:
    unique = dedupe(postings)
    screened = [screen(p) for p in unique]
    kept = [s for s in screened if s.keep]
    assessed = [o["evaluation"] for o in offers if o.get("evaluation") and "error" not in o["evaluation"]]
    decisions = Counter(e["decision"] for e in assessed)
    lines = [f"1 read      {len(postings):>3} postings",
             f"2 dedupe    {len(unique):>3} unique ({len(postings) - len(unique)} duplicate)",
             f"3 screen    {len(kept):>3} kept in code"]
    for reason, n in Counter(s.reason for s in screened if not s.keep).most_common():
        lines.append(f"              {n} dropped: {reason}")
    lines.append(f"4 assess    {len(assessed):>3} new, by the model, checked in code: "
                 + ", ".join(f"{decisions[d]} {d}" for d in ("Apply", "Consider", "Discard")))
    lines.append("5 decide    you label them on the page (Yes / No and why)")
    return lines


def main() -> int:
    ap = argparse.ArgumentParser(description="Offline demo on recorded data.")
    ap.add_argument("--page", type=Path, help="also build the consultation page here")
    ap.add_argument("--keep", type=Path, help="keep the state (S3 layout) in this directory")
    args = ap.parse_args()

    data = json.loads((DEMO / "postings.json").read_text(encoding="utf-8"))
    answers = json.loads((DEMO / "answers.json").read_text(encoding="utf-8"))
    day1 = _postings(data["day1"])
    day2 = day1 + _postings(data["day2"])  # yesterday's postings are still on the boards

    client, system = RecordedClient(answers), evaluate.system_prompt()
    evaluator = lambda p: evaluate.evaluate(client, p, system, MODEL)  # noqa: E731

    with tempfile.TemporaryDirectory() as tmp:
        state = args.keep or Path(tmp)
        store, sent = DirStore(state), list[str]()
        _run_day(store, DAY1, day1, evaluator, sent)
        recap = _run_day(store, DAY2, day2, evaluator, sent)
        offers = [json.loads(f.read_text(encoding="utf-8")) for f in sorted((state / "offers").glob("*.json"))]

        print("Kestrel offline demo · sample persona 'Alex' (examples/)\n")
        print("\n".join(funnel(day2, offers)))
        print(f"\nThe Slack recap of {DAY2}:\n")
        print(recap)
        print("\nWhat the code changed in the model's answers:")
        for o in offers:
            for check in (o.get("evaluation") or {}).get("checks") or []:
                print(f"  {o['company']} · {o['title']}: {check}")

        if args.page:
            spec = importlib.util.spec_from_file_location("build_page", ROOT / "scripts" / "build_page.py")
            assert spec and spec.loader
            build_page = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(build_page)
            offers_file = state / "offers.json"
            offers_file.write_text(json.dumps(offers, ensure_ascii=False), encoding="utf-8")
            presence = {f.stem: json.loads(f.read_text(encoding="utf-8"))["postings"]
                        for f in sorted((state / "presence").glob("*.json"))}
            history = state / "history.json"
            history.write_text(json.dumps({"seen": store.load("seen.json"), "presence": presence}), encoding="utf-8")
            print()
            build_page.build(offers_file, history, None, DEMO / "companies.yaml", args.page, DEMO / "candidates.yaml")
    print(f"\nPlaces are labelled from the profile, e.g. '{labels()['home']}'. Nothing left this machine.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
