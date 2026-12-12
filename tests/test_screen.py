"""Step 3 tests: the filter in code, with the sample profile (examples/profile.yaml)."""
import unittest

from kestrel.models import Posting
from kestrel.screen import labels, place, screen


def post(title, location="Amsterdam, Netherlands", remote=False):
    return Posting("X", "ashby", "1", title, location, "https://x", "text", "2026-11-21", remote)


class Places(unittest.TestCase):
    def test_home_wins_over_other_locations(self):
        self.assertEqual(place("New York; Amsterdam Office ; London Office", False), "home")

    def test_remote_in_the_country_and_emea(self):
        self.assertEqual(place("Remote Ireland; Remote, Netherlands", False), "remote_country")
        self.assertEqual(place("Netherlands (Remote)", False), "remote_country")
        self.assertEqual(place("Remote - EMEA; Remote - Spain", False), "remote_eu")

    def test_rest_of_the_country_and_europe_are_recognised(self):
        self.assertEqual(place("Rotterdam, South Holland, NLD", False), "country")
        self.assertEqual(place("Berlin, Germany", False), "europe")

    def test_only_non_european_locations_are_outside(self):
        self.assertEqual(place("Remote-Friendly, United States", False), "outside")
        self.assertEqual(place("Bangalore, India; Remote, Canada", False), "outside")

    def test_remote_in_one_named_country_is_not_remote_eu(self):
        self.assertEqual(place("Remote, United Kingdom", False), "europe")

    def test_bare_remote_does_not_hide_named_locations(self):
        self.assertEqual(place("Remote; Remote - Mexico; Remote - Argentina", False), "outside")
        self.assertEqual(place("Remote-Friendly (Travel Required) | Canada", False), "outside")

    def test_cities_written_without_their_country(self):
        for loc, where in (("Gurugram", "outside"), ("Rochester, MN", "outside"), ("APAC, Remote", "outside"),
                           ("Bristol", "europe"), ("Remote AT", "europe"), ("Utrecht", "country"),
                           ("Remote NL", "remote_country")):
            self.assertEqual(place(loc, False), where, loc)

    def test_regions_and_codes_without_their_country_are_outside(self):
        for loc in ("Ontario - Remote", "Pennsylvania - Philadelphia", "AU-New South Wales-Remote",
                    "Escazu, CRI", "Mohali, IND", "Office Based - Taipei, Taiwan", "Cape Town"):
            self.assertEqual(place(loc, False), "outside", loc)
        self.assertEqual(place("Ontario - Remote; Remote - EMEA", False), "remote_eu")
        self.assertEqual(place("Munich", False), "europe")

    def test_unrecognised_location_is_not_dropped(self):
        self.assertEqual(place("Remote", False), "unknown")
        self.assertEqual(place("", False), "unknown")

    def test_country_only_counts_as_remote_in_the_country(self):
        self.assertEqual(place("Acme Netherlands; Acme Helsinki; Acme UK", False), "remote_country")
        self.assertEqual(place("Netherlands", False), "remote_country")
        self.assertEqual(place("Eindhoven, Netherlands", False), "country")

    def test_multiple_locations_in_the_country_are_to_verify(self):
        self.assertEqual(place("Netherlands, Multiple Locations", False), "unknown")

    def test_labels_come_from_the_profile(self):
        self.assertEqual(labels()["home"], "Amsterdam area")
        self.assertEqual(labels()["country"], "Netherlands outside Amsterdam area")


class Roles(unittest.TestCase):
    def keep(self, title, **kw):
        return screen(post(title, **kw)).keep

    def test_target_roles_pass(self):
        for t in ["Senior Platform Engineer", "Staff Site Reliability Engineer", "SRE, Payments",
                  "Senior Infrastructure Engineer (m/f/d)", "Cloud Platform Engineer",
                  "DevOps Engineer", "Developer Experience Engineer"]:
            self.assertTrue(self.keep(t), t)

    def test_roles_to_ignore_are_dropped(self):
        for t in ["Platform Engineering Intern 6 Months", "Junior DevOps Engineer",
                  "Engineering Manager, Platform", "Director of Infrastructure",
                  "Frontend Platform Engineer", "Sales Engineer, Cloud", "Support Engineer, Kubernetes"]:
            self.assertFalse(self.keep(t), t)

    def test_unrelated_titles_are_dropped(self):
        self.assertEqual(screen(post("Office Coordinator")).reason, "title outside the target roles")

    def test_ignored_title_names_its_group(self):
        self.assertEqual(screen(post("Engineering Manager, SRE")).reason, "role to ignore: people management")

    def test_out_of_reach_location_drops_a_good_title(self):
        s = screen(post("Senior Platform Engineer", location="Seattle, WA, USA"))
        self.assertEqual((s.keep, s.reason), (False, "location out of reach"))


class NoRelocation(unittest.TestCase):
    def test_only_home_or_remote_is_kept(self):
        for loc, remote, kept in (("Amsterdam", False, True), ("Remote - EMEA", True, True),
                                  ("Netherlands (Remote)", True, True), ("Rotterdam, Netherlands", False, False),
                                  ("London, United Kingdom", False, False), ("Remote, United Kingdom", True, False)):
            self.assertEqual(screen(post("Senior Platform Engineer", location=loc, remote=remote)).keep, kept, loc)


if __name__ == "__main__":
    unittest.main()
