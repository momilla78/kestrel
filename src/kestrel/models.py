"""The one shape every job board is normalised into."""
import hashlib
from dataclasses import asdict, dataclass

from .text import normalise


@dataclass(frozen=True)
class Posting:
    company: str
    ats: str
    source_id: str  # the board's own id for the posting
    title: str
    location: str
    url: str
    text: str
    published: str  # ISO date as given by the board, "" if unknown
    remote: bool

    @property
    def fingerprint(self) -> str:
        """Same company, title and text: the same posting, wherever it was read
        and whatever id the board gave it."""
        key = "|".join((normalise(self.company), normalise(self.title), normalise(self.text)))
        return hashlib.sha256(key.encode()).hexdigest()[:16]

    @property
    def title_key(self) -> str:
        """Company and title only: spots a posting withdrawn and republished
        with an edited text."""
        key = "|".join((normalise(self.company), normalise(self.title)))
        return hashlib.sha256(key.encode()).hexdigest()[:16]

    @property
    def simhash(self) -> str:
        """64-bit SimHash of the text's word 3-grams, hex: near-identical texts differ in few bits,
        so a posting reposted with small edits is still recognised (statistics).
        Empty when there is no text."""
        words = normalise(self.text).split()
        if not words:
            return ""  # no text read (e.g. a Workday posting the filter dropped): nothing to compare
        grams = [" ".join(words[i:i + 3]) for i in range(max(1, len(words) - 2))]
        weights = [0] * 64
        for g in grams:
            h = int.from_bytes(hashlib.blake2b(g.encode(), digest_size=8).digest(), "big")
            for bit in range(64):
                weights[bit] += 1 if h >> bit & 1 else -1
        return f"{sum(1 << b for b in range(64) if weights[b] > 0):016x}"

    def to_dict(self) -> dict:
        return asdict(self) | {"fingerprint": self.fingerprint, "title_key": self.title_key}


def dedupe(postings: list[Posting]) -> list[Posting]:
    """Keep the first posting for each fingerprint, preserving order."""
    seen: set[str] = set()
    out = []
    for p in postings:
        if p.fingerprint not in seen:
            seen.add(p.fingerprint)
            out.append(p)
    return out
