"""Consultation page: links that come from ATS feeds never become a javascript: or data: href."""
import importlib.util
import json
import pathlib
import re
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_page", ROOT / "scripts" / "build_page.py")
build_page = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_page)
from kestrel import profile  # noqa: E402  (the module above puts src/ on the path)


def offer(fp: str, url: str) -> dict:
    return {"fingerprint": fp, "company": "X", "title": "Platform Engineer", "location": "Amsterdam",
            "url": url, "place": "home", "first_seen": "2026-12-08"}


class OfferLinks(unittest.TestCase):
    def test_only_https_links_are_kept_and_the_offer_stays(self):
        rows = [offer("a" * 16, "https://jobs.example.com/1"), offer("b" * 16, "javascript:alert(document.cookie)"),
                offer("c" * 16, "data:text/html,<script>x</script>"), offer("d" * 16, "http://jobs.example.com/2")]
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "offers.json"
            path.write_text(json.dumps(rows), encoding="utf-8")
            urls = {o["fingerprint"][0]: o["url"] for o in build_page._offers(path)}
        self.assertEqual(urls, {"a": "https://jobs.example.com/1", "b": "", "c": "", "d": ""})

    def test_every_dynamic_href_in_the_template_goes_through_the_https_guard(self):
        """Not a list of known fields: any href built from data, today's or a future one, must be
        esc(httpsOnly(...)) or a fixed https:// prefix followed by escaped text."""
        template = build_page.TEMPLATE.read_text(encoding="utf-8")
        self.assertIn('const httpsOnly = u => /^https:\\/\\//.test(', template)
        dynamic = [h for h in re.findall(r'href\s*=\s*["\']([^"\']*)["\']', template) if "${" in h]
        self.assertGreaterEqual(len(dynamic), 5)  # the guard below must have something to check
        guarded = re.compile(r"\$\{esc\(httpsOnly\([^()]+\)\)\}")
        fixed_scheme = re.compile(r"https://\$\{esc\([^()]+\)\}")
        for href in dynamic:
            self.assertTrue(guarded.fullmatch(href) or fixed_scheme.fullmatch(href), f"unguarded href: {href}")
        self.assertNotRegex(template, r"\.href\s*=|setAttribute\(\s*[\"']href")  # no href set outside the markup


def rating(*levels: str) -> dict:
    keys = ("sector", "growth", "english", "home")
    return {k: {"level": lv, "evidence": "e", "src": "javascript:alert(1)"} for k, lv in zip(keys, levels, strict=False)}  # fewer levels: a criterion left unrated


class Companies(unittest.TestCase):
    PROF = profile.load()

    def test_class_is_scored_in_code_from_the_profile_thresholds(self):
        self.assertEqual(build_page.rate(rating("strong", "strong", "strong", "medium"), self.PROF)["tier"], "A")
        self.assertEqual(build_page.rate(rating("strong", "strong", "medium", "medium"), self.PROF)["tier"], "B")
        r = build_page.rate(rating("weak", "medium", "strong", "weak"), self.PROF)
        self.assertEqual((r["tier"], r["score"], r["max"]), ("C", 7, 12))
        self.assertEqual(r["rating"]["sector"]["src"], "")  # only https sources become links
        self.assertEqual(build_page.rate(rating("strong", "strong", "strong"), self.PROF), {"tier": "U"})
        self.assertEqual(build_page.rate(rating("strong", "huge", "strong", "strong"), self.PROF), {"tier": "U"})

    def test_register_decides_and_completes_the_candidates(self):
        register = [{"name": "Rated Co", "status": "✅", "ats": "manual", "ats_slug": "r", "reason": "own portal"},
                    {"name": "Listed Co", "status": "❌", "ats": "lever", "ats_slug": "l", "reason": "listed"},
                    {"name": "Parked Co", "status": "✅", "ats": "ashby", "ats_slug": "p", "not_yet": "language"}]
        candidates = [{"name": "Rated Co", "rating": rating("strong", "strong", "strong", "strong"),
                       "manual": {"careers": "javascript:x", "why_not": "w"}},
                      {"name": "New Co", "rating": rating("weak", "weak", "weak", "weak"),
                       "screen": {"verdict": "drop", "url": "data:x"}}]
        rows, parked = build_page.companies_data(register, candidates, self.PROF)
        by = {r["name"]: r for r in rows}
        self.assertEqual([r["name"] for r in rows], ["Rated Co", "New Co", "Listed Co", "Parked Co"])
        self.assertEqual((by["Rated Co"]["decision"], by["Rated Co"]["blocked"]), ("✅", True))
        self.assertEqual(by["Rated Co"]["manual"], {"careers": "", "why_not": "own portal"})  # no unsafe link
        self.assertEqual((by["New Co"]["decision"], by["New Co"]["screen"]["url"]), ("", ""))
        self.assertEqual((by["Listed Co"]["tier"], by["Listed Co"]["why"]), ("U", "listed"))
        self.assertEqual(parked, [{"company": "Parked Co", "note": "language"}])

    def test_a_candidate_without_a_name_is_refused(self):
        with self.assertRaises(SystemExit):
            build_page.companies_data([], [{"website": "x.example.com"}], self.PROF)


class Build(unittest.TestCase):
    def test_page_is_built_with_every_placeholder_filled(self):
        with tempfile.TemporaryDirectory() as d:
            offers, out = pathlib.Path(d) / "offers.json", pathlib.Path(d) / "page.html"
            offers.write_text(json.dumps([offer("a" * 16, "https://jobs.example.com/1")]), encoding="utf-8")
            build_page.build(offers, None, None, ROOT / "examples" / "companies.yaml", out)
            html = out.read_text(encoding="utf-8")
        self.assertNotRegex(html, r"__[A-Z]+__")
        self.assertIn("https://jobs.example.com/1", html)
        self.assertIn("Amsterdam area", html)  # place label from the profile

    def test_offers_out_of_reach_are_not_offered_for_labelling(self):
        rows = [offer("a" * 16, "https://x/1"), offer("b" * 16, "https://x/2") | {"place": "outside"},
                offer("c" * 16, "https://x/3") | {"evaluation": {"location": {"verdict": "no"}}}]
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "offers.json"
            path.write_text(json.dumps(rows), encoding="utf-8")
            self.assertEqual([o["fingerprint"][0] for o in build_page._offers(path)], ["a"])


if __name__ == "__main__":
    unittest.main()
