"""Read the company register (companies.yaml)."""
from dataclasses import dataclass
from pathlib import Path

import yaml

APPROVED = "✅"


@dataclass(frozen=True)
class Company:
    name: str
    status: str
    ats: str
    ats_slug: str
    not_yet: str = ""  # liked but not for now: read daily, reported apart


def load(path: Path) -> list[Company]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = []
    for i, row in enumerate(data.get("companies") or []):
        missing = [k for k in ("name", "status", "ats", "ats_slug") if not row.get(k)]
        if missing:
            raise ValueError(f"{path}: company #{i} ({row.get('name', '?')}) missing {missing}")
        out.append(Company(row["name"], row["status"], row["ats"], row["ats_slug"], str(row.get("not_yet") or "")))
    return out


def approved(companies: list[Company]) -> list[Company]:
    return [c for c in companies if c.status == APPROVED]
