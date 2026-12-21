"""Step 1 tests: board parsing, text clean-up, fingerprints, register, polite HTTP.
Synthetic payloads only; no network."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kestrel import companies, http
from kestrel.ats import amazon, ashby, greenhouse, teamtailor
from kestrel.models import dedupe
from kestrel.text import html_to_text, normalise

ASHBY = {"jobs": [
    {"id": "a1", "title": "Senior Platform Engineer", "location": "Amsterdam",
     "secondaryLocations": [{"location": "Rotterdam"}], "jobUrl": "https://jobs.ashbyhq.com/x/a1",
     "descriptionPlain": "Lead enterprise go-lives.", "publishedAt": "2026-11-06T10:00:00Z",
     "isListed": True, "isRemote": False, "workplaceType": "Hybrid"},
    {"id": "a2", "title": "Hidden", "isListed": False},
    {"id": "a3", "title": "Deployment Lead", "location": "Remote EMEA", "jobUrl": "https://jobs.ashbyhq.com/x/a3",
     "descriptionPlain": "Text", "publishedAt": "", "workplaceType": "Remote"},
]}

GREENHOUSE = {"jobs": [
    {"id": 7, "title": "Engagement Manager (m/f/d)", "location": {"name": "Remote, Netherlands"},
     "absolute_url": "https://job-boards.greenhouse.io/x/jobs/7",
     "content": "&lt;p&gt;Own the &lt;strong&gt;delivery&lt;/strong&gt;&lt;/p&gt;&lt;ul&gt;&lt;li&gt;PMP&lt;/li&gt;&lt;/ul&gt;",
     "first_published": "2026-11-15T08:00:00-05:00"},
]}


class BoardParsing(unittest.TestCase):
    def test_ashby_skips_unlisted_and_merges_locations(self):
        jobs = ashby.parse("X", ASHBY)
        self.assertEqual([j.source_id for j in jobs], ["a1", "a3"])
        self.assertEqual(jobs[0].location, "Amsterdam; Rotterdam")
        self.assertEqual(jobs[0].published, "2026-11-06")
        self.assertFalse(jobs[0].remote)
        self.assertTrue(jobs[1].remote)

    def test_ashby_url_never_asks_for_compensation(self):
        self.assertIn("includeCompensation=false", ashby.board_url("acme"))

    def test_greenhouse_unescapes_html_into_text(self):
        (job,) = greenhouse.parse("X", GREENHOUSE)
        self.assertEqual(job.text, "Own the delivery\n\nPMP")
        self.assertTrue(job.remote)
        self.assertEqual(job.published, "2026-11-15")

    def test_slug_is_url_encoded(self):
        self.assertTrue(greenhouse.board_url("a/b").endswith("/boards/a%2Fb/jobs?content=true"))


class Fingerprints(unittest.TestCase):
    def test_gender_suffix_and_punctuation_do_not_matter(self):
        self.assertEqual(normalise("Engagement Manager (m/f/d)"), normalise("engagement manager!"))

    def test_same_posting_on_two_ids_is_one(self):
        a = greenhouse.parse("X", GREENHOUSE)[0]
        b = a.__class__(**{**a.__dict__, "source_id": "99", "url": "https://other"})
        self.assertEqual(len(dedupe([a, b])), 1)

    def test_edited_text_keeps_title_key(self):
        a = greenhouse.parse("X", GREENHOUSE)[0]
        b = a.__class__(**{**a.__dict__, "text": "New text"})
        self.assertNotEqual(a.fingerprint, b.fingerprint)
        self.assertEqual(a.title_key, b.title_key)

    def test_html_to_text_empty(self):
        self.assertEqual(html_to_text(""), "")


class Register(unittest.TestCase):
    def _write(self, body: str) -> Path:
        f = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8")
        f.write(body)
        f.close()
        self.addCleanup(Path(f.name).unlink)
        return Path(f.name)

    def test_only_approved_companies_are_read(self):
        p = self._write('companies:\n'
                        '  - {name: A, status: "✅", ats: ashby, ats_slug: a}\n'
                        '  - {name: B, status: "👀", ats: lever, ats_slug: b}\n'
                        '  - {name: C, status: "❌", ats: ashby, ats_slug: c}\n')
        self.assertEqual([c.name for c in companies.approved(companies.load(p))], ["A"])

    def test_missing_field_is_an_error(self):
        p = self._write('companies:\n  - {name: A, status: "✅", ats: ashby}\n')
        with self.assertRaises(ValueError):
            companies.load(p)

    def test_unreadable_companies_are_reported_not_failed(self):
        from kestrel import fetch
        p = self._write('companies:\n  - {name: S, status: "✅", ats: blocked, ats_slug: s}\n')
        self.assertEqual(fetch.fetch_all(p), ([], [], {}))

    def test_atss_are_read_in_parallel_and_results_keep_register_order(self):
        import threading
        from kestrel import fetch
        from kestrel.models import Posting
        p = self._write('companies:\n'
                        '  - {name: A1, status: "✅", ats: slow, ats_slug: a1}\n'
                        '  - {name: B1, status: "✅", ats: fast, ats_slug: b1}\n'
                        '  - {name: A2, status: "✅", ats: slow, ats_slug: a2}\n')
        fast_ran = threading.Event()
        seen = []

        def posting(company, slug):
            return [Posting(company=company, ats="x", source_id=slug, title=f"Role {slug}", location="Amsterdam",
                            url=f"https://x/{slug}", text=f"Text {slug}", published="", remote=False)]

        class Slow:  # waits for the other ATS: only returns at once if both run together
            @staticmethod
            def fetch(company, slug):
                seen.append(slug)
                if slug == "a2":
                    raise http.FetchError("HTTP 404")
                return posting(company, slug) if fast_ran.wait(2) else []

        class Fast:
            @staticmethod
            def fetch(company, slug):
                fast_ran.set()
                return posting(company, slug)

        with mock.patch.dict(fetch.READERS, {"slow": Slow, "fast": Fast}):
            postings, errors, counts = fetch.fetch_all(p)
        self.assertEqual([x.source_id for x in postings], ["a1", "b1"])
        self.assertEqual(errors, ["A2: HTTP 404"])
        self.assertEqual(counts, {"A1": 1, "B1": 1, "A2": None})
        self.assertEqual(seen, ["a1", "a2"])  # one ATS, one after the other

    def test_real_register_loads(self):
        root = Path(__file__).resolve().parents[1]
        self.assertTrue(companies.approved(companies.load(root / "examples" / "companies.yaml")))


class PoliteHttp(unittest.TestCase):
    def setUp(self):
        http._robots.clear()
        http._last_hit.clear()

    def test_refuses_plain_http(self):
        with self.assertRaises(http.FetchError):
            http.get_json("http://example.com/x")

    def test_robots_4xx_means_allowed(self):
        calls = [(401, b""), (200, b'{"jobs": []}')]
        with mock.patch.object(http, "_get", side_effect=calls):
            self.assertEqual(http.get_json("https://api.example.com/x"), {"jobs": []})

    def test_robots_disallow_is_respected(self):
        with mock.patch.object(http, "_get", return_value=(200, b"User-agent: *\nDisallow: /x")):
            with self.assertRaises(http.FetchError):
                http.get_json("https://api.example.com/x")

    def test_spacing_holds_across_threads(self):
        import threading, time
        stamps = []

        def fake_get(url, accept="*/*", body=None):
            if url.endswith("/robots.txt"):
                return 404, b""
            stamps.append(time.monotonic())
            return 200, b"{}"

        with mock.patch.object(http, "_get", side_effect=fake_get):
            threads = [threading.Thread(target=http.get_json, args=(f"https://api.example.com/{i}", 0.2))
                       for i in range(3)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        stamps.sort()
        self.assertEqual(len(stamps), 3)
        self.assertTrue(all(b - a >= 0.19 for a, b in zip(stamps, stamps[1:])), stamps)

    def test_first_request_is_spaced_from_robots(self):
        import time
        stamps = []

        def fake_get(url, accept="*/*", body=None):
            stamps.append(time.monotonic())
            return (404, b"") if url.endswith("/robots.txt") else (200, b"{}")

        with mock.patch.object(http, "_get", side_effect=fake_get):
            http.get_json("https://api.example.com/x", 0.2)
        self.assertGreaterEqual(stamps[1] - stamps[0], 0.19)

    def test_robots_5xx_stops_crawling(self):
        with mock.patch.object(http, "_get", return_value=(503, b"")):
            with self.assertRaises(http.FetchError):
                http.get_json("https://api.example.com/x")


class Redirects(unittest.TestCase):
    """A redirect obeys the rules of the first request: https, robots.txt, spacing, size."""

    def setUp(self):
        http._robots.clear()
        http._last_hit.clear()
        self.handler = http._SameRulesRedirects()

    def follow(self, start: str, target: str):
        import urllib.request
        req = urllib.request.Request(start, headers={"User-Agent": http.USER_AGENT})
        return self.handler.redirect_request(req, None, 302, "Found", {}, target)

    def test_redirect_to_plain_http_is_refused(self):
        with self.assertRaises(http.FetchError):
            self.follow("https://jobs.example.com/feed", "http://jobs.example.com/feed")

    def test_redirect_into_a_path_the_new_host_forbids_is_refused(self):
        http._robots["https://other.example.org"] = http.Robots("User-agent: *\nDisallow: /private")
        with self.assertRaises(http.FetchError):
            self.follow("https://jobs.example.com/feed", "https://other.example.org/private/feed")

    def test_redirect_on_the_same_host_still_reads_its_robots(self):
        http._robots["https://jobs.example.com"] = http.Robots("User-agent: *\nDisallow: /admin")
        with self.assertRaises(http.FetchError):
            self.follow("https://jobs.example.com/feed", "https://jobs.example.com/admin/feed")
        self.assertIsNotNone(self.follow("https://jobs.example.com/feed", "https://jobs.example.com/feed2"))

    def test_robots_of_the_new_host_is_fetched_when_unknown(self):
        with mock.patch.object(http, "_get", return_value=(200, b"User-agent: *\nDisallow: /")) as get:
            with self.assertRaises(http.FetchError):
                self.follow("https://jobs.example.com/feed", "https://other.example.org/feed")
        get.assert_called_once_with("https://other.example.org/robots.txt")

    def test_a_moved_robots_txt_is_followed_without_asking_robots_about_itself(self):
        with mock.patch.object(http, "_get") as get:
            self.assertIsNotNone(self.follow("https://jobs.example.com/robots.txt",
                                             "https://other.example.org/robots.txt"))
        get.assert_not_called()

    def test_spacing_of_the_new_host_is_kept(self):
        import time
        http._robots["https://other.example.org"] = None
        http._last_hit["https://other.example.org"] = time.monotonic()
        with mock.patch.object(http, "MIN_INTERVAL_S", 0.2):
            start = time.monotonic()
            self.follow("https://jobs.example.com/feed", "https://other.example.org/feed")
        self.assertGreaterEqual(time.monotonic() - start, 0.19)

    def test_an_answer_over_the_cap_is_refused(self):
        import io

        class Resp(io.BytesIO):
            def geturl(self):
                return "https://jobs.example.com/feed"

        with mock.patch.object(http, "MAX_BYTES", 10):
            self.assertEqual(http._read_capped(Resp(b"x" * 10)), b"x" * 10)
            with self.assertRaises(http.FetchError):
                http._read_capped(Resp(b"x" * 11))


TEAMTAILOR = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:tt="https://teamtailor.com/locations"><channel>
<item><title>Network Development Project Manager</title>
<description>&lt;p&gt;Lead the &lt;strong&gt;rollout&lt;/strong&gt;&lt;/p&gt;</description>
<pubDate>Mon, 20 Jul 2026 09:00:00 +0200</pubDate>
<link>https://careers.example.eu/jobs/1-pm</link><remoteStatus>fully</remoteStatus><guid>g-1</guid>
<tt:locations><tt:location><tt:city>Amsterdam</tt:city><tt:country>Netherlands</tt:country></tt:location>
<tt:location><tt:city>Lisbon</tt:city><tt:country>Portugal</tt:country></tt:location></tt:locations>
</item></channel></rss>"""

AMAZON = {"hits": 1, "jobs": [{
    "id_icims": "10425126", "title": "Senior Platform Engineer, EC2",
    "normalized_location": "Amsterdam, NH, NLD", "job_path": "/en/jobs/10425126/x",
    "posted_date": "June 9, 2026", "description": "<p>Run the platform</p>",
    "basic_qualifications": "- 5+ years in platform engineering", "preferred_qualifications": ""}]}


class MoreBoards(unittest.TestCase):
    def test_teamtailor_rss(self):
        (job,) = teamtailor.parse("Globex", TEAMTAILOR)
        self.assertEqual(job.location, "Amsterdam, Netherlands; Lisbon, Portugal")
        self.assertEqual(job.text, "Lead the rollout")
        self.assertEqual(job.published, "2026-07-20")
        self.assertTrue(job.remote)

    def test_teamtailor_rejects_bad_xml_and_bad_slug(self):
        with self.assertRaises(http.FetchError):
            teamtailor.parse("X", b"<rss><item>")
        with self.assertRaises(http.FetchError):
            teamtailor.board_url("evil.com/x")

    def test_amazon(self):
        (job,) = amazon.parse("Amazon", AMAZON)
        self.assertEqual(job.url, "https://www.amazon.jobs/en/jobs/10425126/x")
        self.assertEqual(job.published, "2026-06-09")
        self.assertIn("Basic qualifications", job.text)
        self.assertNotIn("Preferred", job.text)

    def test_amazon_stops_when_all_hits_read(self):
        with mock.patch.object(amazon, "get_json", return_value=AMAZON) as g:
            self.assertEqual(len(amazon.fetch("Amazon", "NLD")), 1)
            self.assertEqual(g.call_count, 1)


if __name__ == "__main__":
    unittest.main()


class Personio(unittest.TestCase):
    XML = b"""<?xml version="1.0" encoding="UTF-8"?><workzag-jobs><position><id>42</id>
    <office>Amsterdam</office><additionalOffices><office>Utrecht</office></additionalOffices>
    <name>Director of Product and Engineering Operations</name>
    <jobDescriptions><jobDescription><name>Mission</name><value><![CDATA[<p>Run quarterly planning.</p>]]></value></jobDescription></jobDescriptions>
    <createdAt>2026-11-17T09:45:16+00:00</createdAt></position></workzag-jobs>"""

    def test_feed_becomes_postings(self):
        from kestrel.ats import personio
        p = personio.parse("Initech", "initech", self.XML)[0]
        self.assertEqual((p.title, p.location, p.url, p.published, p.remote),
                         ("Director of Product and Engineering Operations", "Amsterdam; Utrecht",
                          "https://initech.jobs.personio.de/job/42", "2026-11-17", False))
        self.assertIn("Run quarterly planning.", p.text)

    def test_slug_must_be_a_bare_subdomain(self):
        from kestrel.ats import personio
        from kestrel.http import FetchError
        with self.assertRaises(FetchError):
            personio.board_url("evil.com/x")


class PersonioGermanOnly(unittest.TestCase):
    FEED = ('<workzag-jobs><position><id>1</id><name>Delivery Manager</name><office>Amsterdam</office>'
            '<jobDescriptions>{}</jobDescriptions></position></workzag-jobs>')

    def test_text_missing_in_english_comes_from_the_german_feed(self):
        from kestrel.ats import personio
        de = '<jobDescription><name>Aufgaben</name><value>Du leitest Projekte.</value></jobDescription>'
        feeds = [self.FEED.format("").encode(), self.FEED.format(de).encode()]
        with mock.patch.object(personio, "get_bytes", side_effect=feeds) as g:
            (job,) = personio.fetch("X", "x")
        self.assertIn("Du leitest Projekte.", job.text)
        self.assertTrue(g.call_args_list[1].args[0].endswith("?language=de"))

    def test_one_request_when_every_text_is_there(self):
        from kestrel.ats import personio
        en = '<jobDescription><name>Tasks</name><value>Lead.</value></jobDescription>'
        with mock.patch.object(personio, "get_bytes", return_value=self.FEED.format(en).encode()) as g:
            personio.fetch("X", "x")
        self.assertEqual(g.call_count, 1)


class Lever(unittest.TestCase):
    JOB = {"id": "abc", "text": "Delivery Manager", "workplaceType": "hybrid", "createdAt": 1794497574000,
           "categories": {"location": "Amsterdam", "allLocations": ["Amsterdam", "Rotterdam"]},
           "descriptionPlain": "Lead client programs.", "hostedUrl": "https://jobs.lever.co/umbrella/abc",
           "lists": [{"text": "You bring", "content": "<li>PMP</li>"}],
           "additionalPlain": "Salary: 90,000 EUR"}

    def test_postings_without_the_salary_block(self):
        from kestrel.ats import lever
        (p,) = lever.parse("Umbrella", [self.JOB])
        self.assertEqual((p.title, p.location, p.published, p.remote, p.url),
                         ("Delivery Manager", "Amsterdam; Rotterdam", "2026-11-12", False, "https://jobs.lever.co/umbrella/abc"))
        self.assertEqual(p.text, "Lead client programs.\n\nYou bring\nPMP")
        self.assertNotIn("90,000", p.text)

    def test_eu_instance_and_bad_slugs(self):
        from kestrel.ats import lever
        self.assertEqual(lever.board_url("eu/hooli"), "https://api.eu.lever.co/v0/postings/hooli?mode=json")
        for bad in ("x/hooli", "evil.com?a", ""):
            with self.assertRaises(http.FetchError):
                lever.board_url(bad)
        with mock.patch.object(lever, "get_json", return_value={"ok": False, "error": "Document not found"}):
            with self.assertRaises(http.FetchError):
                lever.fetch("Hooli", "hooli")



class Workday(unittest.TestCase):
    FACETS = [{"facetParameter": "locationMainGroup", "values": [
        {"facetParameter": "locations", "values": [
            {"descriptor": "Amsterdam, Netherlands", "id": "b1"},
            {"descriptor": "Netherlands - Rotterdam", "id": "m1"},
            {"descriptor": "Remote, Netherlands", "id": "r1"},
            {"descriptor": "Remote, Ireland", "id": "i1"}]},
        {"facetParameter": "locationCountry", "values": [{"descriptor": "Netherlands", "id": "de"}]}]}]
    LIST = {"total": 2, "jobPostings": [
        {"title": "Senior Platform Engineer", "locationsText": "Amsterdam, Netherlands",
         "externalPath": "/job/Amsterdam/SPE_R1", "bulletFields": ["R1"]},
        {"title": "Account Executive", "locationsText": "Remote, Netherlands",
         "externalPath": "/job/Remote/AE_R2", "bulletFields": ["R2"]}]}
    PAGE = (b'<html><script type="application/ld+json">{"@type": "JobPosting", "title": "Senior Platform '
            b'Engineer", "description": "Run the rollout", "datePosted": "2026-11-20", '
            b'"jobLocation": {"address": {"addressLocality": "Amsterdam", "addressCountry": "Netherlands"}}}</script></html>')

    def test_slug_is_validated(self):
        from kestrel.ats import workday
        self.assertEqual(workday.base("acme.wd3/Careers"),
                         ("https://acme.wd3.myworkdayjobs.com/Careers", "https://acme.wd3.myworkdayjobs.com/wday/cxs/acme/Careers"))
        for bad in ("evil.com/x", "acme.wd3", "acme.wd3/../x"):
            with self.assertRaises(http.FetchError):
                workday.base(bad)

    def test_only_home_and_remote_in_the_country_are_asked_for(self):
        from kestrel.ats import workday
        self.assertEqual(workday.location_filter(self.FACETS), {"locations": ["b1", "r1"]})

    def test_text_is_read_only_for_postings_the_filter_keeps(self):
        from kestrel.ats import workday
        with mock.patch.object(workday, "post_json", side_effect=[{"facets": self.FACETS}, self.LIST]), \
                mock.patch.object(workday, "get_bytes", return_value=self.PAGE) as page:
            eng, ae = workday.fetch("Acme", "acme.wd3/Careers")
        page.assert_called_once()
        self.assertEqual(page.call_args.args[0], "https://acme.wd3.myworkdayjobs.com/Careers/job/Amsterdam/SPE_R1")
        self.assertEqual((eng.location, eng.published, eng.text, eng.remote),
                         ("Amsterdam, Netherlands", "2026-11-20", "Run the rollout", False))
        self.assertEqual((ae.text, ae.source_id, ae.simhash), ("", "R2", ""))

    def test_n_locations_falls_back_to_the_page_address_and_bad_pages_fail(self):
        from kestrel.ats import workday
        stub = workday.parse_item("Acme", "https://acme.wd3.myworkdayjobs.com/Careers",
                                  {"title": "Platform Engineer", "locationsText": "3 Locations", "externalPath": "/job/x"})
        self.assertEqual(workday.parse_detail(stub, self.PAGE.decode()).location, "Amsterdam, Netherlands")
        with self.assertRaises(http.FetchError):
            workday.parse_detail(stub, "<html>no data</html>")

    def test_no_wanted_location_means_no_search(self):
        from kestrel.ats import workday
        with mock.patch.object(workday, "post_json", return_value={"facets": []}) as post:
            self.assertEqual(workday.fetch("Acme", "acme.wd3/Careers"), [])
        post.assert_called_once()

    def test_search_is_a_post_with_a_json_body_under_the_same_rules(self):
        http._robots.clear(); http._last_hit.clear()
        calls = [(404, b""), (200, b'{"total": 0}')]
        with mock.patch.object(http, "_get", side_effect=calls) as g:
            self.assertEqual(http.post_json("https://acme.example.com/jobs", {"limit": 1}), {"total": 0})
        self.assertEqual(g.call_args.args[2], b'{"limit": 1}')
        with self.assertRaises(http.FetchError):
            http.post_json("http://acme.example.com/jobs", {})


class RobotsRfc9309(unittest.TestCase):
    MS = "User-agent: *\nDisallow: /\nAllow: /$\nAllow: /api/pcsx\n"

    def test_longest_match_wins_over_order(self):
        r = http.Robots(self.MS)
        self.assertTrue(r.can_fetch("https://x.com/api/pcsx/search?location=Netherlands"))
        self.assertTrue(r.can_fetch("https://x.com/"))
        self.assertFalse(r.can_fetch("https://x.com/careers/job/1"))

    def test_wildcards_end_anchor_and_ties(self):
        r = http.Robots("User-agent: *\nDisallow: /*.pdf$\nDisallow: /jobs\nAllow: /jobs\n")
        self.assertFalse(r.can_fetch("https://x.com/a/b.pdf"))
        self.assertTrue(r.can_fetch("https://x.com/a/b.pdf?x=1"))
        self.assertTrue(r.can_fetch("https://x.com/jobs/1"))  # tie: Allow wins

    def test_our_group_beats_star_and_shared_agent_lines(self):
        r = http.Robots("User-agent: Googlebot\nUser-agent: kestrel\nDisallow: /private\n\nUser-agent: *\nDisallow: /\n")
        self.assertTrue(r.can_fetch("https://x.com/jobs"))
        self.assertFalse(r.can_fetch("https://x.com/private/1"))
        self.assertTrue(http.Robots("User-agent: *\nDisallow:\n").can_fetch("https://x.com/anything"))


class Microsoft(unittest.TestCase):
    SEARCH = {"data": {"count": 22, "positions": [
        {"id": 11, "displayJobId": "200001", "name": "Senior Platform Engineer",
         "locations": ["Netherlands, Multiple Locations, Multiple Locations"], "postedTs": 1794497574,
         "workLocationOption": "onsite", "positionUrl": "/careers/job/11"},
        {"id": 12, "displayJobId": "200002", "name": "Account Executive", "locations": ["Netherlands, Amsterdam, Amsterdam"],
         "postedTs": 1794497574, "workLocationOption": "onsite", "positionUrl": "/careers/job/12"}]}}
    DETAIL = {"data": {"jobDescription": "<p>Run the <b>platform</b></p>", "efcustomTextRequiredTravel": "0-25 %",
                       "publicUrl": "https://apply.careers.microsoft.com/careers/job/11"}}

    def test_text_only_for_kept_postings_and_multiple_locations_is_to_verify(self):
        from kestrel.ats import microsoft
        from kestrel.screen import screen
        with mock.patch.object(microsoft, "get_json", side_effect=[self.SEARCH, self.DETAIL]) as g:
            eng, ae = microsoft.fetch("Microsoft", "Netherlands")
        self.assertEqual(g.call_count, 2)  # first search page only, even though more may exist
        self.assertIn("start=0", g.call_args_list[0].args[0])
        self.assertIn("position_id=11", g.call_args.args[0])
        self.assertEqual(eng.text, "Travel: 0-25 %\nRun the platform")
        self.assertEqual((eng.published, eng.source_id, ae.text), ("2026-11-12", "200001", ""))
        self.assertEqual(screen(eng).place, "unknown")

    def test_slug_is_a_location_name(self):
        from kestrel.ats import microsoft
        with self.assertRaises(http.FetchError):
            microsoft.search_url("x&domain=evil.com", 0)


class Google(unittest.TestCase):
    @staticmethod
    def page(rows):
        data = json.dumps([rows, None, len(rows), 20])
        return ("<script>AF_initDataCallback({key: 'ds:0', hash: '1', data:[1], sideChannel: {}});</script>"
                f"<script>AF_initDataCallback({{key: 'ds:1', hash: '2', data:{data}, sideChannel: {{}}}});</script>").encode()

    ROW = ["123", "Site Reliability Engineer, Cloud", "signin", [None, "<ul><li>Run launches</li></ul>"],
           [None, "<p>PMP</p>"], "x", None, "Google", "en-US", [["Amsterdam, Netherlands", [], "Amsterdam"]],
           [None, "<p>About</p>"], [2], [1794922718, 0]]

    def test_rows_become_postings_and_repeats_count_once(self):
        from kestrel.ats import google
        with mock.patch.object(google, "get_bytes", side_effect=[self.page([self.ROW]), self.page([self.ROW])]) as g:
            jobs = google.fetch("Google", "Amsterdam, Netherlands | site reliability; platform engineer")
        self.assertEqual(g.call_count, 2)
        self.assertNotIn("page=", g.call_args_list[0].args[0])
        (p,) = jobs
        self.assertEqual((p.title, p.location, p.published), ("Site Reliability Engineer, Cloud", "Amsterdam, Netherlands", "2026-11-17"))
        self.assertEqual(p.url, "https://www.google.com/about/careers/applications/jobs/results/123-site-reliability-engineer-cloud")
        self.assertEqual(p.text, "About the job\nAbout\n\nResponsibilities\nRun launches\n\nQualifications\nPMP")

    def test_slug_and_missing_data_are_refused(self):
        from kestrel.ats import google
        for bad in ("Amsterdam", "Amsterdam | x&page=2", "Amsterdam | " + "; ".join(["q"] * 7)):
            with self.assertRaises(http.FetchError):
                google.searches(bad)
        with self.assertRaises(http.FetchError):
            google.jobs_on_page("<html></html>")
