"""Step 3 of the funnel: the filter in code, before any model.

It drops only the clear cases and labels the rest:
- a title among the roles to ignore, or outside the target roles (profile.yaml `titles`);
- a location plainly out of reach (criteria.md §5 B3).
Kept: the home area (on site or hybrid), remote work from the home country, the EU/EMEA or
anywhere, and unclear locations, for the model to read. Duplicates are removed earlier, by
fingerprint.
"""
import re
from dataclasses import dataclass

from . import profile
from .models import Posting

_REMOTE = re.compile(r"remote|home[\s-]?based|home\s*office|virtual|anywhere", re.I)
_EU_WIDE = re.compile(r"emea|europe|\beu\b", re.I)
# "<Country>, Multiple Locations": any office in the country, home possibly included. Kept as
# "to verify", so the model decides on the text (B3), even next to other countries.
_MULTIPLE = re.compile(r"multiple\s+locations", re.I)
_EUROPE = re.compile(
    r"emea|europe|\beu\b|german|deutschland|\bdeu\b|\bdach\b|berlin|munich|m[uü]nchen|frankfurt|hamburg"
    r"|cologne|k[oö]ln|stuttgart|leipzig|\buk\b|united\s+kingdom|england|london|ireland|dublin|netherlands|amsterdam"
    r"|france|paris|spain|madrid|barcelona|portugal|lisbon|switzerland|zurich|z[uü]rich|austria"
    r"|vienna|wien|poland|warsaw|wroc|prague|czech|sweden|stockholm|gothenburg|denmark|copenhagen"
    r"|norway|oslo|finland|helsinki|belgium|brussels|ital|milan|rome|estonia|tallinn|latvia|riga"
    r"|lithuania|vilnius|romania|bucharest|bulgaria|sofia|hungary|budapest|greece|athens|croatia"
    r"|bosnia|serbia|belgrade|slovakia|slovenia|luxembourg|kosovo|cyprus|malta|iceland|ukraine"
    r"|istanbul|turk|tirana|albania|bristol|manchester|leiden|munsbach|remote\s+at\b",
    re.I,
)
_OUTSIDE = re.compile(
    r"united\s+states|\busa?\b|america|canada|toronto|vancouver|alberta|india|bangalore|bengaluru"
    r"|hyderabad|pune|japan|tokyo|australia|sydney|melbourne|singapore|brazil|s[aã]o\s+paulo|mexico"
    r"|argentina|colombia|chile|china|shanghai|shenzhen|beijing|hong\s+kong|korea|seoul|ksa|saudi"
    r"|riyadh|uae|dubai|abu\s+dhabi|israel|tel\s+aviv|new\s+york|san\s+francisco|seattle|austin"
    r"|boston|chicago|denver|atlanta|los\s+angeles|washington|virginia|texas|california|reston"
    r"|charlotte|philippines|manila|vietnam|indonesia|malaysia|new\s+zealand|south\s+africa"
    r"|gurugram|gurgaon|mumbai|delhi|noida|chennai|kolkata|rochester|sioux\s+falls|connecticut|stamford"
    r"|silicon\s+valley|cupertino|palo\s+alto|san\s+jose|ottawa|montr[eé]al|montgomery|auckland|kuala\s+lumpur"
    r"|\bapac\b|\busca\b|\bnz\b"
    # Provinces, states and country codes written without their country ("Ontario - Remote").
    r"|ontario|quebec|british\s+columbia|pennsylvania|philadelphia|wisconsin|new\s+jersey|idaho"
    r"|north\s+carolina|new\s+south\s+wales|taiwan|taipei|cape\s+town|costa\s+rica|\bcri\b|\bind\b"
    r"|\b(ny|nyc|ca|tx|wa|ma|va|nc|il|co|ga|mn|sd)\b",
    re.I,
)

# Best to worst. The first three are kept as they are; the others are kept with a label.
PLACES = ["home", "remote_country", "remote_eu", "country", "europe", "unknown", "outside"]
OUT_OF_REACH = {"country", "europe", "outside"}  # dropped: home area or remote only


def labels() -> dict[str, str]:
    p = profile.load()
    return {
        "home": p.home_label,
        "remote_country": f"remote {p.country_label}",
        "remote_eu": "remote EU/EMEA",
        "country": f"{p.country_label} outside {p.home_label}",
        "europe": "other European country",
        "unknown": "location to verify",
        "outside": "outside Europe",
    }


def place(location: str, remote: bool) -> str:
    """Best place among the posting's locations (they are ';' or '|' separated)."""
    prof = profile.load()
    country_only = re.compile(rf"^(?:[\w.&-]+\s+)?(?:{prof.country_names})$", re.I)
    parts = [p.strip() for p in re.split(r"[;|]", location) if p.strip()] or [""]
    found, named = [], []
    for part in parts:
        is_remote = bool(_REMOTE.search(part)) or (remote and len(parts) == 1)
        named.append(bool(prof.country.search(part) and _MULTIPLE.search(part)) and not is_remote)
        if prof.home.search(part):
            p = "home"
        elif named[-1]:
            p = "unknown"
        elif prof.country.search(part):
            # The country alone ("Netherlands", "Acme Netherlands"): hiring anywhere in it.
            p = "remote_country" if is_remote or country_only.match(part) else "country"
        elif _EUROPE.search(part):
            # Remote in one named country (e.g. "Remote, United Kingdom") is not remote EU-wide.
            p = "remote_eu" if is_remote and _EU_WIDE.search(part) else "europe"
        elif _OUTSIDE.search(part):
            p = "outside"
        else:
            p = "unknown"
        found.append(p)
    # A bare "Remote" says nothing when other locations are named.
    known = [p for p in found if p != "unknown"] or found
    best = min(known, key=PLACES.index)
    return "unknown" if any(named) and best in OUT_OF_REACH else best


# Work from home anywhere in the country, said only in the title or the text while the board names
# one city ("Platform Engineer, remote" in Rotterdam).
_AT_HOME = r"(?:remote|home[\s-]?office|work(?:ing)?\s+from\s+home)"
_REMOTE_TITLE = re.compile(r"\bremote\b|home[\s-]?office", re.I)


def says_remote(p: Posting) -> bool:
    country = profile.load().country_names
    text = (rf"(?:fully|100\s?%)[\s-]*{_AT_HOME}|home[\s-]?office[\s-]based|remote[\s-]first"
            rf"|{_AT_HOME}[\s-]*(?:based|within|in|across|from|anywhere)[^.\n]{{0,25}}(?:{country}|europe|emea|\beu\b)"
            rf"|(?:{country})\s*[(,–-]\s*remote\b")
    return bool(_REMOTE_TITLE.search(p.title) or re.search(text, p.text, re.I))


@dataclass(frozen=True)
class Screen:
    keep: bool
    reason: str  # why dropped, or "" when kept
    place: str


def screen(p: Posting) -> Screen:
    where = place(p.location, p.remote)
    if where == "country" and says_remote(p):
        where = "unknown"  # to verify: the model reads the text and decides (B3)
    prof = profile.load()
    for label, rx in prof.ignore:
        if rx.search(p.title):
            return Screen(False, f"role to ignore: {label}", where)
    if not prof.target.search(p.title):
        return Screen(False, "title outside the target roles", where)
    if where in OUT_OF_REACH:
        return Screen(False, "location out of reach", where)
    return Screen(True, "", where)
