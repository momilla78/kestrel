"""The search profile: the sample loads, a broken one is refused with the missing key named."""
import unittest
from pathlib import Path

import yaml

from kestrel import profile

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "profile.yaml"


class Profile(unittest.TestCase):
    def test_sample_profile_loads(self):
        p = profile.parse(SAMPLE.read_text(encoding="utf-8"))
        self.assertEqual((p.candidate, p.language, p.apply, p.consider), ("Alex", "Dutch", 75, 60))
        self.assertTrue(p.target.search("Senior Platform Engineer"))
        self.assertTrue(p.country.search("Rotterdam"))
        self.assertEqual([w.name for w in p.waivers], ["Spanish"])

    def test_missing_key_is_named(self):
        data = yaml.safe_load(SAMPLE.read_text(encoding="utf-8"))
        del data["location"]["home"]["pattern"]
        with self.assertRaisesRegex(ValueError, "location.home.pattern"):
            profile.parse(yaml.safe_dump(data))

    def test_company_rating_is_optional_and_checked(self):
        data = yaml.safe_load(SAMPLE.read_text(encoding="utf-8"))
        p = profile.parse(yaml.safe_dump(data))
        self.assertEqual(dict(p.company_criteria)["home"], "Amsterdam presence")
        self.assertEqual((p.priority_score, p.monitor_score), (11, 10))
        data["company_rating"].pop("priority")
        with self.assertRaisesRegex(ValueError, "company_rating"):
            profile.parse(yaml.safe_dump(data))
        data.pop("company_rating")
        self.assertEqual(profile.parse(yaml.safe_dump(data)).company_criteria, ())

    def test_pay_floor_is_optional(self):
        data = yaml.safe_load(SAMPLE.read_text(encoding="utf-8"))
        data.pop("pay_floor")
        self.assertIsNone(profile.parse(yaml.safe_dump(data)).pay_floor)


if __name__ == "__main__":
    unittest.main()
