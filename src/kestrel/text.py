"""Turn job-board HTML into plain text, and normalise text for comparison."""
import html
import re
from html.parser import HTMLParser

_BLOCK_TAGS = {"p", "br", "li", "ul", "ol", "div", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(markup: str) -> str:
    """Plain text from HTML. Greenhouse sends HTML that is itself entity-escaped,
    so it is unescaped once before parsing."""
    if not markup:
        return ""
    parser = _TextExtractor()
    parser.feed(html.unescape(markup) if "&lt;" in markup else markup)
    parser.close()
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def normalise(text: str) -> str:
    """Lower-case, punctuation-free, single-spaced: for fingerprints only."""
    text = re.sub(r"\(\s*[mfwdx](\s*/\s*[mfwdx])+\s*\)", " ", text.lower())  # (m/f/d)
    text = re.sub(r"[^\w]+", " ", text)
    return " ".join(text.split())
