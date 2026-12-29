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
        n = max(1, len(words) - 2)
        hashes = int.from_bytes(b"".join(
            hashlib.blake2b(" ".join(words[i:i + 3]).encode(), digest_size=8).digest() for i in range(n)), "big")
        # All the 64-bit hashes side by side in one number: each bit is counted over all of them at
        # once. A Python loop over grams and bits takes minutes of the Lambda's 15 on a large register.
        lowest = int.from_bytes(b"\0\0\0\0\0\0\0\1" * n, "big")
        return f"{sum(1 << b for b in range(64) if 2 * (hashes >> b & lowest).bit_count() > n):016x}"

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
