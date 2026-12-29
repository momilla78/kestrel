"""What one bad board, one failed call or one ambiguous sentence must not do (no network, no model)."""
from http.client import IncompleteRead, RemoteDisconnected
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from kestrel import daily, evaluate, fetch, http
from kestrel.models import Posting
from kestrel.screen import screen
from kestrel.state import DirStore

HOME = "Amsterdam, Netherlands"


def posting(title, n, company="A", text="text"):
    return Posting(company, "ashby", str(n), title, HOME, f"https://x/{n}", f"{text} {n}", "2026-12-01", False)


def assessed(score):
    where = {"verdict": "yes", "quote": ""}
    return {"decision": "Apply" if score >= 75 else "Consider", "screening_probability": score, "content_match": score,
            "location": where, "language": {"level": "none", "quote": ""}}


class Recap(unittest.TestCase):
    def setUp(self):
        self.store = DirStore(Path(tempfile.mkdtemp()))
        self.base = posting("Site Reliability Engineer base", 0)
        self.day("2026-12-01", [], None)

    def day(self, day, new, evaluator, **kw):
        return daily.run(self.store, [self.base, *new], [], {"A": 1}, day, lambda text: None, evaluator=evaluator, **kw)

    def test_an_offer_waiting_for_the_recap_is_not_called_reposted(self):
        new = [posting("Site Reliability Engineer one", 1)]
        self.day("2026-12-02", new, lambda p: assessed(65))
        text = self.day("2026-12-04", new, lambda p: assessed(65))
        self.assertIn("Site Reliability Engineer one", text)
        self.assertNotIn("reposted", text)

    def test_the_same_title_with_a_new_posting_is_called_reposted(self):
        old = posting("Site Reliability Engineer one", 1)
        self.day("2026-12-02", [old], lambda p: assessed(65))
        with mock.patch.object(Posting, "fingerprint", property(lambda p: p.source_id.rjust(16, "0"))):
            text = self.day("2026-12-04", [posting("Site Reliability Engineer one", 9)], lambda p: assessed(65))
        self.assertIn("reposted", text)

    def test_a_failed_assessment_is_tried_again_and_a_late_apply_is_announced(self):
        new = [posting("Site Reliability Engineer one", 1)]
        text = self.day("2026-12-02", new, lambda p: {"error": "ThrottlingException"})
        self.assertIn("1 assessments failed", text)
        self.assertIn("Site Reliability Engineer one", self.day("2026-12-03", new, lambda p: assessed(90)))

    def test_a_failing_assessment_stops_after_max_tries(self):
        new, calls = [posting("Site Reliability Engineer one", 1)], []
        for d in range(2, 9):
            self.day(f"2026-12-0{d}", new, lambda p: calls.append(p.title) or {"error": "x"})
        self.assertEqual(len(calls), daily.MAX_TRIES)

    def test_a_run_that_stopped_after_assessing_is_not_paid_twice(self):
        new, calls = [posting("Site Reliability Engineer one", 1)], []
        def evaluator(p):
            calls.append(p.title)
            return assessed(65)
        with self.assertRaises(OSError):
            daily.run(self.store, [self.base, *new], [], {"A": 1}, "2026-12-02",
                      mock.Mock(side_effect=OSError("Slack down")), evaluator=evaluator)
        self.day("2026-12-02", new, evaluator)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.store.load(f"offers/{new[0].fingerprint}.json")["jr"], "JR-0001")
        self.day("2026-12-03", [*new, posting("Site Reliability Engineer two", 2)], evaluator)
        self.assertNotEqual(self.store.load(f"offers/{posting('Site Reliability Engineer two', 2).fingerprint}.json")["jr"], "JR-0001")

    def test_an_offer_of_a_company_parked_meanwhile_goes_to_the_parked_summary(self):
        new = [posting("Site Reliability Engineer one", 1, company="B")]
        self.day("2026-12-02", new, lambda p: assessed(65))
        self.day("2026-12-04", new, lambda p: assessed(65), parked=frozenset({"B"}))
        self.assertEqual(self.store.load("meta.json")["parked_queue"], [new[0].fingerprint])


class Boards(unittest.TestCase):
    def test_any_failure_of_one_board_stays_with_that_company(self):
        broken = [RemoteDisconnected("cut"), ConnectionResetError(), IncompleteRead(b"x"),
                  AttributeError("null"), UnicodeDecodeError("utf-8", b"x", 0, 1, "bad")]
        company = mock.Mock(ats="ashby", ats_slug="a")
        company.name = "A"
        for e in broken:
            with self.subTest(e=type(e).__name__), mock.patch.dict(fetch.READERS, ashby=mock.Mock(fetch=mock.Mock(side_effect=e))):
                found, error = fetch._read(company)
                self.assertIsNone(found)
                self.assertTrue(error.startswith("A: "))

    def test_a_dead_ats_is_given_up_after_a_few_companies(self):
        reader = mock.Mock(fetch=mock.Mock(side_effect=http.FetchError("timed out")))
        group = [mock.Mock(ats="ashby") for _ in range(62)]
        with mock.patch.dict(fetch.READERS, ashby=reader):
            done = fetch._read_group(group)
        self.assertEqual((len(done), reader.fetch.call_count), (62, fetch.MAX_DOWN))

    def test_a_hostile_robots_txt_is_matched_in_linear_time(self):
        start = time.monotonic()
        self.assertFalse(http.Robots._matches("/" + "*a" * 12 + "*b", "/" + "a" * 5000))
        self.assertLess(time.monotonic() - start, 1)
        for pattern, path, want in (("/a*b$", "/axxb", True), ("/a*b$", "/axxbc", False), ("/a$", "/a", True),
                                    ("/a$", "/ab", False), ("/a", "/ab", True), ("*/x", "/y/x/z", True), ("/a*a$", "/a", False)):
            self.assertIs(http.Robots._matches(pattern, path), want, (pattern, path))


class Pay(unittest.TestCase):
    def test_the_sentence_next_to_the_pay_survives(self):
        text, _ = evaluate.strip_salary("We offer competitive compensation. Fluent Dutch is mandatory. Range 90k to 110k.")
        self.assertEqual(text, "Fluent Dutch is mandatory.")


class LocalLanguage(unittest.TestCase):
    def verdict(self, line):
        p = posting("Site Reliability Engineer", 1, text=line)
        out = {"posting_language": "EN", "decision": "Apply", "content_match": 88, "screening_probability": 88,
               "blocking_filter": "", "location": {"verdict": "yes", "quote": ""}, "language": {"level": "none", "quote": ""},
               "office": {"days_per_week": -1, "quote": ""}, "role_family": "other", "gap_tags": [], "strength_tags": []}
        return evaluate._checked(out, f"Location: {HOME}\n{line}", False, {}, p)["decision"]

    def test_the_country_and_the_adjective_are_not_the_language(self):
        for line in ("We are an AI-native company with Dutch retailers.", "An excellent opportunity to join our Dutch team.",
                     "Fluent in English, Dutch not required.", "Excellent English. Dutch is not required.", "Excellent benefits, Dutch pension."):
            self.assertEqual(self.verdict(line), "Apply", line)

    def test_a_required_level_is_found(self):
        for line in ("Fluent Dutch and English.", "Native Dutch sales manager wanted.", "Fluent Dutch you use every day.",
                     "Dutch at C1 level.", "Excellent Dutch communication skills.", "Near-native Dutch.", "Fluency in Dutch.",
                     "Dutch and English, both fluent.", "Je spreekt vloeiend Nederlands en Engels.", "Nederlands is je moedertaal."):
            self.assertEqual(self.verdict(line), "Discard", line)

    def test_an_invented_place_quote_does_not_discard(self):
        p = posting("Site Reliability Engineer", 1)
        out = {"posting_language": "EN", "decision": "Discard", "content_match": 88, "screening_probability": 88,
               "blocking_filter": "B3", "location": {"verdict": "no", "quote": "Onsite in Atlantis"},
               "language": {"level": "none", "quote": ""}, "office": {"days_per_week": -1, "quote": ""},
               "role_family": "other", "gap_tags": [], "strength_tags": []}
        out = evaluate._checked(out, f"Location: {HOME}\ntext", False, {}, p)
        self.assertEqual((out["location"]["verdict"], out["decision"]), ("unclear", "Apply"))


class MisreadLocations(unittest.TestCase):
    def verdict(self, quote, location):
        p = Posting("A", "ashby", "1", "Platform Engineer", location, "https://x/1", quote, "2026-12-01", False)
        out = {"content_match": 80, "screening_probability": 80, "blocking_filter": "B3 location",
               "role_family": "platform", "location": {"verdict": "no", "quote": quote},
               "language": {"level": "none", "quote": ""}, "office": {"days_per_week": -1, "quote": ""}}
        done = evaluate._checked(out, f"{location}\n{quote}", False, {}, p)
        return done["location"]["verdict"], done["decision"]

    def test_a_quote_placing_the_job_at_home_is_not_discarded(self):
        quote = "This position is based in Amsterdam, relocation support is provided."
        self.assertEqual(self.verdict(quote, HOME), ("unclear", "Apply"))
        self.assertEqual(self.verdict(quote, "Berlin, Germany"), ("no", "Discard"))
        self.assertEqual(self.verdict("This position is not based in Amsterdam.", HOME), ("no", "Discard"))

    def test_remote_said_only_in_the_title_or_the_text_is_to_verify(self):
        def kept(title, text, location="Rotterdam, Netherlands"):
            return screen(Posting("A", "ashby", "1", title, location, "https://x/1", text, "2026-12-01", False)).keep
        self.assertTrue(kept("Platform Engineer, remote", "text"))
        self.assertTrue(kept("Platform Engineer", "You can work from home anywhere in the Netherlands."))
        self.assertFalse(kept("Platform Engineer", "You manage remote sites from our Rotterdam office."))
        self.assertFalse(kept("Platform Engineer, remote", "text", "Berlin, Germany"))


if __name__ == "__main__":
    unittest.main()
