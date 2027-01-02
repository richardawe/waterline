"""A small standard-library reader for the pages the fetchers parse: the
text blocks (headings, paragraphs) and tables of a page, in page order.
No new dependency (the server cannot install packages right now)."""

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from html.parser import HTMLParser

BLOCK_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "caption", "li", "div", "span", "strong"}


class _Reader(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list = []  # ("text", tag, text) | ("table", rows)
        self._text: list[str] = []
        self._tag = None
        self._tables: list[list] = []
        self._row = None
        self._cell = None
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag == "table":
            self._flush()
            self._tables.append([])
        elif tag == "tr" and self._tables:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")
        elif tag in BLOCK_TAGS and not self._tables:
            self._flush()
            self._tag = tag

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(_squash("".join(self._cell)))
            self._cell = None
        elif tag == "tr" and self._row is not None and self._tables:
            if any(c for c in self._row):
                self._tables[-1].append(self._row)
            self._row = None
        elif tag == "table" and self._tables:
            self.blocks.append(("table", self._tables.pop()))
        elif tag in BLOCK_TAGS and not self._tables:
            self._flush()

    def handle_data(self, data):
        if self._skip:
            return
        if self._cell is not None:
            self._cell.append(data)
        elif not self._tables:
            self._text.append(data)

    def _flush(self):
        text = _squash("".join(self._text))
        if text:
            self.blocks.append(("text", self._tag or "p", text))
        self._text, self._tag = [], None

    def close(self):
        super().close()
        self._flush()


def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def read(html: str) -> list:
    r = _Reader()
    r.feed(html)
    r.close()
    return r.blocks


def tables_with_context(html: str) -> list[tuple[str, list[list[str]], str]]:
    """Each table with the nearest heading before it and all page text before it."""
    out, heading, before = [], "", []
    for b in read(html):
        if b[0] == "text":
            before.append(b[2])
            if b[1] in ("h1", "h2", "h3", "h4", "caption"):
                heading = b[2]
        else:
            out.append((heading, b[1], " ".join(before)))
    return out


def page_text(html: str) -> str:
    return " ".join(b[2] for b in read(html) if b[0] == "text")


# --- value parsing (published figures only; nothing is estimated) -----------

_MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_date(text) -> str | None:
    """'18-Nov-2026', '18 November 2026', 'November 18, 2026', '2026-11-18'
    or '18/11/2026' (day first, as Nigerian sources write it)."""
    if not text:
        return None
    t = _squash(str(text)).replace(",", " ")
    t = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", t, flags=re.I)
    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", t)
    try:
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        m = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", t)
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        m = re.search(r"\b(\d{1,2})[\s-]+([A-Za-z]{3,9})\.?[\s-]+(\d{4})\b", t)
        if m and m.group(2)[:3].lower() in _MONTHS:
            return date(int(m.group(3)), _MONTHS[m.group(2)[:3].lower()], int(m.group(1))).isoformat()
        m = re.search(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})\s+(\d{4})\b", t)
        if m and m.group(1)[:3].lower() in _MONTHS:
            return date(int(m.group(3)), _MONTHS[m.group(1)[:3].lower()], int(m.group(2))).isoformat()
    except ValueError:
        return None
    return None


def parse_number(text) -> Decimal | None:
    if text is None:
        return None
    t = str(text).replace(",", "").replace("₦", "").replace("%", "").strip()
    t = re.sub(r"^[Nn](?=[\d.])", "", t)
    m = re.search(r"-?\d+(?:\.\d+)?", t)
    if not m:
        return None
    try:
        return Decimal(m.group(0))
    except InvalidOperation:
        return None


def unit_multiplier(header: str) -> int:
    """Amount columns often say their unit in the header: N'm, N'bn, million, billion."""
    h = header.lower().replace("’", "'")
    if re.search(r"(bn|billion)", h):
        return 1_000_000_000
    if re.search(r"(n'm\b|\(m\)|million|n'mn|\bmn\b|\bm\))", h):
        return 1_000_000
    return 1


def naira(text, header: str = "") -> int | None:
    """The full amount in naira, scaled by the unit in the column header."""
    n = parse_number(text)
    if n is None:
        return None
    return int((n * unit_multiplier(header)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def percent(text) -> str | None:
    n = parse_number(text)
    return str(n) if n is not None else None


def column(headers: list[str], *patterns: str) -> int | None:
    """Index of the first header matching any pattern (case-insensitive)."""
    for i, h in enumerate(headers):
        for p in patterns:
            if re.search(p, h, re.I):
                return i
    return None


def key_values(rows: list[list[str]]) -> dict[str, str]:
    """A two-column table of label: value."""
    return {r[0].rstrip(":").strip().lower(): r[1] for r in rows if len(r) >= 2 and r[0]}
