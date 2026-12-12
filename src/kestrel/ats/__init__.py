"""Readers for job boards readable without a browser, keyed by the `ats` value in
companies.yaml. Each module exposes fetch(company, slug) -> list[Posting].

Not here on purpose: SmartRecruiters (its robots.txt disallows every crawler but
LinkedIn's) and TikTok (its job API carries an anti-crawler signature)."""
from . import amazon, ashby, google, greenhouse, lever, microsoft, personio, teamtailor, workday

READERS = {"ashby": ashby, "greenhouse": greenhouse, "teamtailor": teamtailor, "amazon": amazon,
           "personio": personio, "workday": workday, "lever": lever,
           "microsoft": microsoft, "google": google}
