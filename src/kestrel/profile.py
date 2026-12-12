"""The search profile: criteria.md, read by the model, and profile.yaml, applied in code.

Both live in one directory. The first that exists wins:
  1. $KESTREL_PROFILE_DIR;
  2. the copy packaged next to this module (the Lambda build puts it there);
  3. examples/ in the repository (the fictional sample persona).
"""
import functools
import os
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

_PACKAGED = Path(__file__).resolve().parent / "profile"
_EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def directory() -> Path:
    env = os.environ.get("KESTREL_PROFILE_DIR")
    if env:
        return Path(env)
    return _PACKAGED if (_PACKAGED / "profile.yaml").exists() else _EXAMPLES


def _rx(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.I)


@dataclass(frozen=True)
class Waiver:
    name: str
    pattern: str


@dataclass(frozen=True)
class Profile:
    candidate: str
    target: re.Pattern
    ignore: tuple[tuple[str, re.Pattern], ...]
    home_label: str
    home: re.Pattern
    country_label: str
    country_names: str  # pattern text: the country's own names
    country: re.Pattern  # names or places in the country
    language: str  # name of the local language
    language_pattern: str
    fluent_words: str
    native_words: str
    plus_words: str
    waivers: tuple[Waiver, ...]
    role_families: tuple[str, ...]
    gap_tags: tuple[str, ...]
    strength_tags: tuple[str, ...]
    apply: int
    consider: int
    pay_floor: int | None
    # Company rating on the page (optional): (key, label) per criterion, and the class thresholds
    # on the total (strong 3, medium 2, weak 1 per criterion).
    company_criteria: tuple[tuple[str, str], ...] = ()
    priority_score: int = 0
    monitor_score: int = 0


def _required(data: dict, *keys: str):
    node = data
    for i, key in enumerate(keys):
        if not isinstance(node, dict) or key not in node or node[key] in (None, ""):
            raise ValueError(f"profile.yaml: missing {'.'.join(keys[:i + 1])}")
        node = node[key]
    return node


def parse(text: str) -> Profile:
    data = yaml.safe_load(text) or {}
    loc, lang, vocab = (_required(data, k) for k in ("location", "language", "vocabulary"))
    local = _required(data, "language", "local")
    names = _required(data, "location", "country", "names")
    places = loc["country"].get("places") or ""
    pay_floor = data.get("pay_floor")
    rating = data.get("company_rating") or {}
    criteria = tuple((str(k), str(v)) for k, v in (rating.get("criteria") or {}).items())
    if criteria and not all(isinstance(rating.get(k), int) for k in ("priority", "monitor")):
        raise ValueError("profile.yaml: company_rating needs integer priority and monitor thresholds")
    return Profile(
        candidate=str(_required(data, "candidate")),
        target=_rx("|".join(f"(?:{p})" for p in _required(data, "titles", "target"))),
        ignore=tuple((label, _rx(rx)) for label, rx in (_required(data, "titles", "ignore") or {}).items()),
        home_label=str(_required(data, "location", "home", "label")),
        home=_rx(_required(data, "location", "home", "pattern")),
        country_label=str(_required(data, "location", "country", "label")),
        country_names=names,
        country=_rx(names + (f"|{places}" if places else "")),
        language=str(_required(data, "language", "local", "name")),
        language_pattern=_required(data, "language", "local", "pattern"),
        fluent_words=local.get("fluent") or "",
        native_words=local.get("native") or "",
        plus_words=local.get("plus") or "",
        waivers=tuple(Waiver(str(w["name"]), w["pattern"]) for w in lang.get("waivers") or []),
        role_families=tuple(_required(data, "vocabulary", "role_families")),
        gap_tags=tuple(_required(data, "vocabulary", "gap_tags")),
        strength_tags=tuple(_required(data, "vocabulary", "strength_tags")),
        apply=int(_required(data, "thresholds", "apply")),
        consider=int(_required(data, "thresholds", "consider")),
        pay_floor=int(pay_floor) if pay_floor else None,
        company_criteria=criteria,
        priority_score=int(rating.get("priority") or 0) if criteria else 0,
        monitor_score=int(rating.get("monitor") or 0) if criteria else 0,
    )


@functools.lru_cache(maxsize=None)
def load(path: str | None = None) -> Profile:
    """The profile in `path` (a directory), by default directory(). Cached."""
    return parse((Path(path) if path else directory()).joinpath("profile.yaml").read_text(encoding="utf-8"))


def criteria(path: str | None = None) -> str:
    return (Path(path) if path else directory()).joinpath("criteria.md").read_text(encoding="utf-8")
