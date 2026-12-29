"""Step 3 tests: daily run, recap, mute sources, Slack safety. No network, no AWS."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kestrel import notify
from kestrel.daily import run
from kestrel.models import Posting
from kestrel.state import DirStore


def post(title, company="Acme Cloud", location="Amsterdam", text="t", url="https://x/1"):
    return Posting(company, "ashby", title, title, location, url, text, "2026-11-20", False)


_every_day = mock.patch("kestrel.daily.RECAP_EVERY_DAYS", 1)  # most tests below want a full recap every day


def setUpModule():
    _every_day.start()


def tearDownModule():
    _every_day.stop()


class Daily(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = DirStore(Path(self.dir.name))
        self.sent = []

    def day(self, date, postings, counts=None, errors=()):
        counts = counts if counts is not None else {"Acme Cloud": len(postings)}
        return run(self.store, postings, list(errors), counts, date, self.sent.append)

    def test_first_run_records_without_listing(self):
        text = self.day("2026-11-21", [post("Senior Platform Engineer")])
        self.assertIn("First read: 1 relevant postings", text)
        self.assertIn("🆕 0 new", text)
        self.assertNotIn("⚪", text)

    def test_only_new_postings_are_listed_next_day(self):
        self.day("2026-11-21", [post("Senior Platform Engineer")])
        text = self.day("2026-11-22", [post("Senior Platform Engineer"),
                                       post("Staff Platform Engineer", url="https://x/2")])
        self.assertIn("🆕 1 new", text)
        self.assertIn("Staff Platform Engineer", text)
        self.assertNotIn("Senior Platform Engineer", text)

    def test_empty_day_still_sends_a_recap(self):
        self.day("2026-11-21", [post("Senior Platform Engineer")])
        self.day("2026-11-22", [])
        self.assertEqual(len(self.sent), 2)
        self.assertIn("🆕 0 new", self.sent[-1])

    def test_filtered_out_postings_never_appear(self):
        self.day("2026-11-21", [post("Senior Platform Engineer")])
        text = self.day("2026-11-22", [post("Software Engineer", url="https://x/3")])
        self.assertIn("🆕 0 new", text)

    def test_top_five_then_count(self):
        self.day("2026-11-21", [post("Senior Platform Engineer")])
        many = [post(f"Platform Engineer {i}", url=f"https://x/{i}") for i in range(8)]
        text = self.day("2026-11-22", many)
        self.assertEqual(text.count("⚪"), 5)
        self.assertIn("⏳ 3 not assessed", text)

    def test_home_comes_before_remote_and_the_rest_of_the_country_is_dropped(self):
        self.day("2026-11-21", [post("Senior Platform Engineer")])
        text = self.day("2026-11-22", [post("Platform Engineer A", location="Remote - EMEA", url="https://x/a"),
                                       post("Platform Engineer B", location="Amsterdam", url="https://x/b"),
                                       post("Platform Engineer C", location="Rotterdam, Netherlands", url="https://x/c")])
        self.assertLess(text.index("Platform Engineer B"), text.index("Platform Engineer A"))
        self.assertNotIn("Platform Engineer C", text)

    def test_retry_on_the_same_day_posts_once(self):
        self.day("2026-11-21", [post("Senior Platform Engineer")])
        self.assertEqual(self.day("2026-11-21", []), "already posted today")
        self.assertEqual(len(self.sent), 1)

    def test_failed_post_leaves_state_untouched(self):
        def fail(_):
            raise notify.NotifyError("Slack answered HTTP 500")
        with self.assertRaises(notify.NotifyError):
            run(self.store, [post("Senior Platform Engineer")], [], {"Acme Cloud": 1}, "2026-11-21", fail)
        self.assertIsNone(self.store.load("seen.json"))
        self.assertIsNone(self.store.load("runs/2026-11-21.json"))

    def test_mute_source_alerts_once_on_day_two(self):
        self.day("2026-11-20", [post("Senior Platform Engineer")])
        self.day("2026-11-21", [], counts={"Acme Cloud": None}, errors=["Acme Cloud: HTTP 500"])
        day2 = self.day("2026-11-22", [], counts={"Acme Cloud": None}, errors=["Acme Cloud: HTTP 500"])
        day3 = self.day("2026-11-23", [], counts={"Acme Cloud": None}, errors=["Acme Cloud: HTTP 500"])
        self.assertIn("⚠️ Silent source: Acme Cloud (errors for 2 days)", day2)
        self.assertNotIn("⚠️ Silent source", day3)
        self.assertIn("🔇 Still silent: Acme Cloud (errors, 3 days)", day3)

    def test_source_going_to_zero_counts_as_mute(self):
        self.day("2026-11-20", [post("Senior Platform Engineer")])
        self.day("2026-11-21", [], counts={"Acme Cloud": 0})
        self.assertIn("zero postings for 2 days", self.day("2026-11-22", [], counts={"Acme Cloud": 0}))

    def test_third_party_text_is_escaped(self):
        self.day("2026-11-21", [post("Senior Platform Engineer")])
        text = self.day("2026-11-22", [post("DevOps Engineer <!channel> & co", url="https://x/9")])
        self.assertIn("&lt;!channel&gt; &amp; co", text)
        self.assertNotIn("<!channel>", text)

    def test_new_offers_are_archived_with_text(self):
        self.day("2026-11-21", [post("Senior Platform Engineer")])
        p = post("Site Reliability Engineer", url="https://x/5", text="full text")
        self.day("2026-11-22", [p])
        self.assertEqual(self.store.load(f"offers/{p.fingerprint}.json")["text"], "full text")


class ParkedCompanies(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = DirStore(Path(self.dir.name))
        self.sent = []

    def day(self, date, postings, parked=frozenset({"Globex"})):
        return run(self.store, postings, [], {"Acme Cloud": 1, "Globex": 1}, date, self.sent.append, parked=parked)

    def test_parked_offers_stay_out_of_the_recap_and_leave_every_two_weeks(self):
        base = post("Senior Platform Engineer")
        parked = post("Cloud Engineer, Rollouts", company="Globex", url="https://x/9")
        self.day("2026-12-01", [base])
        text = self.day("2026-12-02", [base, parked])
        self.assertNotIn("Globex", text)
        self.assertIn("🆕 0 new", text)
        self.day("2026-12-14", [base, parked])
        self.assertFalse(any("Not yet" in m for m in self.sent))  # 13 days after the first run
        self.day("2026-12-15", [base, parked])
        digest = self.sent[-1]
        self.assertIn("Not yet · 2026-12-01 to 2026-12-15", digest)
        self.assertIn("Cloud Engineer, Rollouts", digest)
        self.day("2026-12-29", [base, parked])
        self.assertIn("0 new relevant postings", self.sent[-1])  # sent even when empty

    def test_no_parked_company_no_summary(self):
        self.day("2026-12-01", [], parked=frozenset())
        self.day("2026-12-30", [], parked=frozenset())
        self.assertEqual(len(self.sent), 2)


class SlackSafety(unittest.TestCase):
    def test_only_slack_webhooks_are_accepted(self):
        with self.assertRaises(notify.NotifyError):
            notify.post("https://evil.example/services/x", "hi")

    def test_bad_link_falls_back_to_plain_text(self):
        self.assertEqual(notify.link("javascript:alert(1)", "a<b"), "a&lt;b")
        self.assertEqual(notify.link("https://x/a|b", "t"), "t")

    def test_error_message_never_contains_the_webhook(self):
        import urllib.error
        hook = "https://hooks.slack.com/services/T000/B000/SECRETPART"
        with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError("boom " + hook)), self.assertRaises(notify.NotifyError) as ctx:
            notify.post(hook, "hi")
        self.assertNotIn("SECRETPART", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()


def assessment(score, decision="Apply", verdict="yes", quote="Hybrid in Amsterdam"):
    return {"decision": decision, "screening_probability": score, "content_match": score,
            "location": {"verdict": verdict, "quote": quote},
            "language": {"level": "none", "quote": ""}, "pay_out_of_scale": False,
            "usage": {"input": 100, "output": 50}}


class DailyWithModel(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = DirStore(Path(self.dir.name))
        self.sent = []
        run(self.store, [post("Senior Platform Engineer")], [], {"Acme Cloud": 1},
            "2026-11-21", self.sent.append)  # baseline day: no model calls

    def day(self, postings, scores):
        by_title = dict(scores)
        ev = lambda p: by_title[p.title]
        return run(self.store, postings, [], {"Acme Cloud": len(postings)}, "2026-11-22",
                   self.sent.append, evaluator=ev)

    def test_out_of_time_postings_wait_and_are_assessed_first_next_run(self):
        called = []
        def ev(p):
            called.append(p.title)
            return assessment(80)
        text = run(self.store, [post("Platform Engineer A", url="https://x/a")], [], {"Acme Cloud": 1},
                   "2026-11-22", self.sent.append, evaluator=ev, time_left=lambda: 60)
        self.assertEqual(called, [])  # under the guard: no model call, the recap still goes out
        self.assertIn("assessed in the next run (out of time)", text)
        self.assertEqual(len(self.store.load("meta.json")["pending_evals"]), 1)
        text = run(self.store, [post("Platform Engineer A", url="https://x/a")], [], {"Acme Cloud": 1},
                   "2026-11-23", self.sent.append, evaluator=ev, time_left=lambda: 600)
        self.assertEqual(called, ["Platform Engineer A"])
        self.assertIn("🕗 1 from an earlier run assessed now", text)
        self.assertNotIn("pending_evals", self.store.load("meta.json"))
        fp = post("Platform Engineer A", url="https://x/a").fingerprint
        self.assertEqual(self.store.load(f"offers/{fp}.json")["evaluation"]["decision"], "Apply")

    def test_over_the_limit_postings_are_assessed_in_the_next_run(self):
        called = []
        def ev(p):
            called.append(p.title)
            return assessment(80)
        two = [post("Platform Engineer A", url="https://x/a"), post("Platform Engineer B", url="https://x/b")]
        with mock.patch("kestrel.daily.MAX_EVALS", 1):
            text = run(self.store, two, [], {"Acme Cloud": 2}, "2026-11-22", self.sent.append, evaluator=ev)
            self.assertIn("assessed in the next run (limit reached)", text)
            self.assertEqual((len(called), len(self.store.load("meta.json")["pending_evals"])), (1, 1))
            run(self.store, two, [], {"Acme Cloud": 2}, "2026-11-23", self.sent.append, evaluator=ev)
        self.assertEqual(sorted(called), ["Platform Engineer A", "Platform Engineer B"])
        self.assertNotIn("pending_evals", self.store.load("meta.json"))

    def test_highest_score_first_with_jr_and_quote(self):
        text = self.day([post("Platform Engineer A", url="https://x/a"),
                         post("Platform Engineer B", url="https://x/b")],
                        {"Platform Engineer A": assessment(62), "Platform Engineer B": assessment(88)})
        self.assertLess(text.index("Platform Engineer B"), text.index("Platform Engineer A"))
        self.assertIn("🟢 *JR-0001*", text)  # first JR goes to the first new posting
        self.assertIn("· *88* Apply", text)
        self.assertIn("Location: yes — “Hybrid in Amsterdam”", text)

    def test_discarded_by_the_model_are_counted_not_listed(self):
        text = self.day([post("Platform Engineer A", url="https://x/a")],
                        {"Platform Engineer A": assessment(30, decision="Discard")})
        self.assertNotIn("Platform Engineer A", text)
        self.assertIn("🗑️ 1 discarded by the model", text)

    def test_failed_assessment_is_listed_and_said(self):
        text = self.day([post("Platform Engineer A", url="https://x/a")],
                        {"Platform Engineer A": {"error": "HTTP 403"}})
        self.assertIn("Platform Engineer A", text)
        self.assertIn("assessment failed", text)

    def test_jr_numbers_continue_across_days_and_are_archived(self):
        a = post("Platform Engineer A", url="https://x/a")
        self.day([a], {"Platform Engineer A": assessment(70)})
        self.assertEqual(self.store.load(f"offers/{a.fingerprint}.json")["jr"], "JR-0001")
        self.assertEqual(self.store.load("meta.json"), {"jr_next": 2, "last_recap": "2026-11-22"})
        self.assertEqual(self.store.load("runs/2026-11-22.json")["tokens"], {"input": 100, "output": 50})

    def test_baseline_day_never_calls_the_model(self):
        self.assertIsNone(self.store.load("meta.json") and None)
        calls = []
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        run(DirStore(Path(d.name)), [post("Platform Engineer A")], [], {"Acme Cloud": 1}, "2026-11-21",
            lambda t: None, evaluator=lambda p: calls.append(p) or assessment(80))
        self.assertEqual(calls, [])


class Presence(unittest.TestCase):
    def test_every_posting_read_is_recorded_daily_kept_or_not(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        store = DirStore(Path(d.name))
        run(store, [post("Senior Platform Engineer"), post("Software Engineer", url="https://x/2")],
            [], {"Acme Cloud": 2}, "2026-11-21", lambda t: None)
        rows = store.load("presence/2026-11-21.json")["postings"]
        self.assertEqual([r[2] for r in rows], ["Senior Platform Engineer", "Software Engineer"])
        self.assertEqual([r[5] for r in rows], [True, False])

    def test_simhash_sees_small_edits_as_near_identical(self):
        text = " ".join(f"word{i}" for i in range(300))
        a = post("PM", text=text).simhash
        b = post("PM", text=text.replace("word150", "changed")).simhash
        c = post("PM", text=" ".join(f"other{i}" for i in range(300))).simhash
        dist = lambda x, y: bin(int(x, 16) ^ int(y, 16)).count("1")  # noqa: E731
        self.assertLessEqual(dist(a, b), 6)
        self.assertGreater(dist(a, c), 16)

    def test_simhash_values_stay_comparable_with_the_days_already_saved(self):
        def by_definition(words):
            grams = [" ".join(words[i:i + 3]) for i in range(max(1, len(words) - 2))]
            hashes = [int.from_bytes(hashlib.blake2b(g.encode(), digest_size=8).digest(), "big") for g in grams]
            return f"{sum(1 << b for b in range(64) if sum(1 if h >> b & 1 else -1 for h in hashes) > 0):016x}"
        for n in (1, 2, 3, 4, 5, 300):  # 4 words give 2 grams: a tie on a bit counts as 0
            words = [f"word{i}" for i in range(n)]
            self.assertEqual(post("PM", text=" ".join(words)).simhash, by_definition(words))


class PageLink(unittest.TestCase):
    def test_every_recap_links_the_page(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        with mock.patch("kestrel.daily.PAGE_URL", "https://example.com/page"):
            text = run(DirStore(Path(d.name)), [], [], {}, "2026-11-22", lambda t: None)
        self.assertIn("<https://example.com/page|Label offers on the Kestrel page>", text)

    def test_no_page_no_link(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        with mock.patch("kestrel.daily.PAGE_URL", ""):
            text = run(DirStore(Path(d.name)), [], [], {}, "2026-11-22", lambda t: None)
        self.assertNotIn("📝", text)


class RecapHeader(unittest.TestCase):
    def test_quiet_day_says_so_with_counts(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        store = DirStore(Path(d.name))
        p = post("Senior Platform Engineer")
        run(store, [p], [], {"Acme Cloud": 1}, "2026-11-21", lambda t: None)
        text = run(store, [p, post("Software Engineer", url="https://x/2")], [], {"Acme Cloud": 2, "Initech": 0},
                   "2026-11-22", lambda t: None)
        self.assertTrue(text.startswith("💤 *Kestrel · 2026-11-22*"))
        self.assertIn("📥 2 postings read · 🎯 1 relevant · 🆕 0 new", text)
        self.assertIn("✅ 2/2 sources read", text)

    def test_errors_put_a_warning_in_the_header(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        text = run(DirStore(Path(d.name)), [], ["Initech: HTTP 500"], {"Initech": None, "Acme Cloud": 0}, "2026-11-22", lambda t: None)
        self.assertTrue(text.startswith("⚠️ *Kestrel"))
        self.assertIn("⚠️ 1/2 sources read · 1 with errors", text)



class RecapEveryThreeDays(unittest.TestCase):
    """Full recap every 3 days, at once for a new Apply, a status line otherwise."""
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.store = DirStore(Path(d.name))
        run(self.store, [post("Senior Platform Engineer")], [], {"Acme Cloud": 1}, "2026-11-21", lambda t: None)

    def day(self, date, postings, decision="Consider"):
        ev = lambda p: {"decision": decision, "screening_probability": 70 if decision == "Consider" else 85,
                        "content_match": 70, "location": {"verdict": "yes", "quote": ""},
                        "language": {"level": "none", "quote": ""}}
        with mock.patch("kestrel.daily.RECAP_EVERY_DAYS", 3):
            return run(self.store, postings, [], {"Acme Cloud": len(postings)}, date, lambda t: None, evaluator=ev)

    def test_offers_wait_for_the_recap_and_a_status_line_goes_out_meanwhile(self):
        first = post("Senior Platform Engineer")
        new = post("Site Reliability Engineer", url="https://x/2")
        text = self.day("2026-11-22", [first, new])
        self.assertTrue(text.startswith("✅ *Kestrel · 2026-11-22* · run ok"))
        self.assertIn("1 waiting for the recap of 2026-11-24", text)
        self.assertNotIn("Site Reliability Engineer", text)
        self.assertIn("2 waiting", self.day("2026-11-23", [first, new, post("Infrastructure Engineer", url="https://x/3")]))
        text = self.day("2026-11-24", [first, new])
        self.assertIn("· since 2026-11-21", text)
        self.assertIn("Site Reliability Engineer", text)
        self.assertIn("Infrastructure Engineer", text)
        self.assertNotIn("recap_queue", self.store.load("meta.json"))

    def test_a_new_apply_goes_out_at_once(self):
        text = self.day("2026-11-22", [post("Senior Platform Engineer"),
                                       post("Site Reliability Engineer", url="https://x/2")], decision="Apply")
        self.assertIn("Site Reliability Engineer", text)
        self.assertEqual(self.store.load("meta.json")["last_recap"], "2026-11-22")


class WritesOnlyWhatTheRoleAllows(unittest.TestCase):
    """The daily role may PutObject only on the keys listed in main.tf (statement WriteState).
    Every key a run writes, on every path (baseline, model, queue, parked summary), must match."""
    MAIN_TF = Path(__file__).resolve().parents[1] / "infra" / "terraform" / "main.tf"

    def allowed(self) -> list[str]:
        import re
        tf = self.MAIN_TF.read_text(encoding="utf-8")
        block = re.search(r'sid\s*=\s*"WriteState".*?resources\s*=\s*\[for key in \[(.*?)\]', tf, re.S)
        self.assertIsNotNone(block, "WriteState statement not found in main.tf")
        return re.findall(r'"([^"]+)"', block.group(1))

    def test_every_key_written_is_in_the_write_list_and_criteria_never_is(self):
        from fnmatch import fnmatchcase

        class Recording(DirStore):
            def save(self, key, value):
                written.add(key)
                super().save(key, value)

        written: set[str] = set()
        with tempfile.TemporaryDirectory() as d:
            store = Recording(Path(d))
            sent: list[str] = []
            parked = frozenset({"Globex"})
            calls = iter(range(1000))

            def ev(p):  # the second call of each run fails: an error is stored too
                return {"error": "HTTP 500"} if next(calls) % 2 else assessment(80)

            postings = [post("Senior Platform Engineer"), post("Cloud Engineer", company="Globex", url="https://x/9")]
            counts = {"Acme Cloud": 1, "Globex": 1}
            run(store, postings, [], counts, "2026-12-01", sent.append, parked=parked)  # baseline
            for day in range(2, 18):
                postings.append(post(f"Platform Engineer {day}", url=f"https://x/{day}"))
                left = iter([1000, 60] * 50)  # out of time every other posting: the queue is used
                run(store, postings, ["Initech: HTTP 500"], counts | {"Initech": None}, f"2026-12-{day:02d}",
                    sent.append, evaluator=ev, time_left=lambda left=left: next(left), parked=parked)
            self.assertTrue(any("Not yet" in m for m in sent))  # the parked summary path ran

        allowed = self.allowed()
        self.assertNotIn("criteria.md", allowed)
        for prefix in ("seen.json", "meta.json", "sources.json", "offers/", "presence/", "runs/"):
            self.assertTrue(any(k.startswith(prefix) for k in written), f"no write under {prefix}")
        for key in sorted(written):
            self.assertTrue(any(fnmatchcase(key, pattern) for pattern in allowed), f"{key} is not in WriteState")
        self.assertRegex(self.MAIN_TF.read_text(encoding="utf-8"),
                         r'sid\s*=\s*"NeverWriteCriteria"\s*effect\s*=\s*"Deny"\s*'
                         r'actions\s*=\s*\[[^\]]*"s3:PutObject"[^\]]*\]\s*'
                         r'resources\s*=\s*\["\$\{aws_s3_bucket\.data\.arn\}/criteria\.md"\]')
