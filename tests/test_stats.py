"""Statistics datasets: pure functions, sample data only."""
import unittest

from kestrel.stats import lifetime_rows, offer_rows, tag_rows

EV = {"decision": "Apply", "screening_probability": 80, "content_match": 90, "location": {"verdict": "yes"},
      "language": {"level": "a_plus"}, "posting_language": "EN", "blocking_filter": "",
      "role_family": "platform", "gap_tags": ["local_language_fluent"], "strength_tags": ["kubernetes", "terraform"]}
OFFER = {"fingerprint": "a" * 16, "company": "X", "title": "SRE", "place": "home", "first_seen": "2026-11-21",
         "evaluation": EV}


class Offers(unittest.TestCase):
    def test_offer_row_has_bands_and_language_cost(self):
        row = offer_rows([OFFER], {"a" * 16: {"first_seen": "2026-11-21", "last_seen": "2026-11-30"}})[0]
        self.assertEqual((row["Score band"], row["Language cost"], row["Days listed"], row["Blocking filter"]),
                         ("75+", 10, 10, "none"))

    def test_unassessed_offer_still_counts(self):
        row = offer_rows([OFFER | {"evaluation": {"error": "x"}}], {})[0]
        self.assertEqual((row["Model decision"], row["Score band"]), ("not assessed", "not assessed"))

    def test_one_tag_row_per_tag(self):
        self.assertEqual(sorted((r["Kind"], r["Tag"]) for r in tag_rows([OFFER])),
                         [("Gap", "local_language_fluent"), ("Strength", "kubernetes"), ("Strength", "terraform")])


class Lifetime(unittest.TestCase):
    def test_reposted_with_small_edit_is_one_group_with_two_versions(self):
        a = ["f1", "Acme", "PM", "t1", "ffffffffffffffff", True, "home"]
        b = ["f2", "Acme", "PM (m/f/d)", "t2", "fffffffffffffff0", True, "home"]  # 4 bits apart
        other = ["f3", "Acme", "Engineer", "t3", "0000000000000000", False, "outside"]
        presence = {"2026-11-22": [a, other], "2026-11-23": [a, other], "2026-11-25": [b]}
        rows = {r["Title"]: r for r in lifetime_rows(presence)}
        pm = rows.get("PM") or rows.get("PM (m/f/d)")
        self.assertEqual((pm["Versions"], pm["Span days"], pm["Days present"], pm["Still open"]), (2, 4, 3, "yes"))
        self.assertEqual(rows["Engineer"]["Still open"], "no")
        self.assertEqual(rows["Engineer"]["Relevant"], "no")

    def test_postings_without_text_are_not_grouped_by_text(self):
        a = ["f1", "Acme", "Account Executive", "t1", "", False, "home"]
        b = ["f2", "Acme", "Designer", "t2", "", False, "home"]
        self.assertEqual(len(lifetime_rows({"2026-11-22": [a, b]})), 2)


if __name__ == "__main__":
    unittest.main()
