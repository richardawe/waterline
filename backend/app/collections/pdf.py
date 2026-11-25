"""A small PDF writer for Collections sales documents, standard library only
(new pip packages can't be installed on the server).

It draws what the document packs need: A4 pages, filled and rounded
rectangles, circles, lines, polygons, link areas and text in the two
standard PDF fonts (Helvetica and Helvetica-Bold, so nothing is embedded),
with word wrapping from the fonts' published character widths. Coordinates
are in points measured from the TOP-left of the page, which is how the
layouts are written; they're flipped to PDF's bottom-left origin here.

Text is encoded as Windows-1252 (WinAnsiEncoding). Characters outside it are
swapped for a close equivalent (the naira sign becomes "N"), never dropped
silently."""

import zlib
from datetime import datetime, timezone

A4 = (595.28, 841.89)
FONTS = {"F1": "Helvetica", "F2": "Helvetica-Bold"}

# Adobe's Helvetica metrics (thousandths of the font size) for codes 32-255 in WinAnsiEncoding.
_WIDTHS = {
    "F1": (
    278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
    1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
    333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
    556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584, 761,
    556, 0, 222, 556, 333, 1000, 556, 556, 333, 1000, 667, 333, 1000, 0, 611, 0,
    0, 222, 222, 333, 333, 350, 556, 1000, 333, 1000, 500, 333, 944, 0, 500, 667,
    278, 333, 556, 556, 556, 556, 260, 556, 333, 737, 370, 556, 584, 333, 737, 333,
    400, 584, 333, 333, 333, 556, 537, 278, 333, 333, 365, 556, 834, 834, 834, 611,
    667, 667, 667, 667, 667, 667, 1000, 722, 667, 667, 667, 667, 278, 278, 278, 278,
    722, 722, 778, 778, 778, 778, 778, 584, 778, 722, 722, 722, 722, 667, 667, 611,
    556, 556, 556, 556, 556, 556, 889, 500, 556, 556, 556, 556, 278, 278, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 584, 611, 556, 556, 556, 556, 500, 556, 500,
    ),
    "F2": (
    278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278,
    556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611,
    975, 722, 722, 722, 722, 667, 611, 778, 722, 278, 556, 722, 611, 833, 722, 778,
    667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333, 278, 333, 584, 556,
    333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611,
    611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584, 761,
    556, 0, 278, 556, 500, 1000, 556, 556, 333, 1000, 667, 333, 1000, 0, 611, 0,
    0, 278, 278, 500, 500, 350, 556, 1000, 333, 1000, 556, 333, 944, 0, 500, 667,
    278, 333, 556, 556, 556, 556, 280, 556, 333, 737, 370, 556, 584, 333, 737, 333,
    400, 584, 333, 333, 333, 611, 556, 278, 333, 333, 365, 556, 834, 834, 834, 611,
    722, 722, 722, 722, 722, 722, 1000, 722, 667, 667, 667, 667, 278, 278, 278, 278,
    722, 722, 778, 778, 778, 778, 778, 584, 778, 722, 722, 722, 722, 667, 667, 611,
    556, 556, 556, 556, 556, 556, 889, 556, 556, 556, 556, 556, 278, 278, 278, 278,
    611, 611, 611, 611, 611, 611, 611, 584, 611, 611, 611, 611, 611, 556, 611, 556,
    ),
}

_SUBST = {"\u20a6": "N", "\u2192": "->", "\u2190": "<-", "\u2713": "", "\u2714": "", "\u2212": "-", "\u2248": "~",
          "\u00a0": " ", "\u2009": " ", "\u202f": " ", "\u2002": " ", "\u2003": " ", "\u2011": "-", "\u2010": "-"}


def clean(text: str) -> str:
    """The text as it will appear: unsupported characters replaced."""
    out = []
    for ch in str(text):
        ch = _SUBST.get(ch, ch)
        try:
            ch.encode("cp1252")
        except UnicodeEncodeError:
            ch = "?"
        out.append(ch)
    return "".join(out)


def width(text: str, font: str = "F1", size: float = 10) -> float:
    table = _WIDTHS[font]
    total = 0
    for b in clean(text).encode("cp1252"):
        total += table[b - 32] if b >= 32 else 0
    return total * size / 1000


def wrap(text: str, font: str, size: float, max_width: float) -> list[str]:
    """Greedy word wrap. Explicit line breaks are kept; a word wider than the
    line is broken by characters."""
    lines: list[str] = []
    for raw in clean(text).split("\n"):
        line = ""
        for word in raw.split(" "):
            trial = f"{line} {word}" if line else word
            if width(trial, font, size) <= max_width:
                line = trial
                continue
            if line:
                lines.append(line)
            while width(word, font, size) > max_width and len(word) > 1:
                cut = len(word)
                while cut > 1 and width(word[:cut], font, size) > max_width:
                    cut -= 1
                lines.append(word[:cut])
                word = word[cut:]
            line = word
        lines.append(line)
    return lines


def _rgb(color) -> tuple[float, float, float]:
    if isinstance(color, str):
        h = color.lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return color


def _n(v: float) -> str:
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


def _pdf_string(text: str) -> bytes:
    raw = clean(text).encode("cp1252")
    return b"(" + raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)").replace(b"\r", b"\\r") + b")"


_K = 0.5523  # bezier control-point factor for circles and rounded corners


class Page:
    def __init__(self, size=A4):
        self.w, self.h = size
        self.ops: list[bytes] = []
        self.links: list[tuple[float, float, float, float, str]] = []

    def _op(self, s: str) -> None:
        self.ops.append(s.encode("latin-1"))

    def _paint(self, fill, stroke, line_width: float) -> str:
        parts = []
        if fill is not None:
            parts.append("%s %s %s rg" % tuple(_n(c) for c in _rgb(fill)))
        if stroke is not None:
            parts.append("%s %s %s RG %s w" % (*(_n(c) for c in _rgb(stroke)), _n(line_width)))
        self._op("q " + " ".join(parts))
        return "B" if fill is not None and stroke is not None else ("f" if fill is not None else "S")

    def rect(self, x, y, w, h, fill=None, stroke=None, line_width=1.0) -> None:
        paint = self._paint(fill, stroke, line_width)
        self._op(f"{_n(x)} {_n(self.h - y - h)} {_n(w)} {_n(h)} re {paint} Q")

    def round_rect(self, x, y, w, h, r, fill=None, stroke=None, line_width=1.0) -> None:
        r = max(0.0, min(r, w / 2, h / 2))
        if r == 0:
            return self.rect(x, y, w, h, fill, stroke, line_width)
        paint = self._paint(fill, stroke, line_width)
        x0, y0, x1, y1 = x, self.h - y - h, x + w, self.h - y
        k = r * _K
        path = [
            f"{_n(x0 + r)} {_n(y0)} m", f"{_n(x1 - r)} {_n(y0)} l",
            f"{_n(x1 - r + k)} {_n(y0)} {_n(x1)} {_n(y0 + r - k)} {_n(x1)} {_n(y0 + r)} c",
            f"{_n(x1)} {_n(y1 - r)} l",
            f"{_n(x1)} {_n(y1 - r + k)} {_n(x1 - r + k)} {_n(y1)} {_n(x1 - r)} {_n(y1)} c",
            f"{_n(x0 + r)} {_n(y1)} l",
            f"{_n(x0 + r - k)} {_n(y1)} {_n(x0)} {_n(y1 - r + k)} {_n(x0)} {_n(y1 - r)} c",
            f"{_n(x0)} {_n(y0 + r)} l",
            f"{_n(x0)} {_n(y0 + r - k)} {_n(x0 + r - k)} {_n(y0)} {_n(x0 + r)} {_n(y0)} c", "h",
        ]
        self._op(" ".join(path) + f" {paint} Q")

    def circle(self, cx, cy, r, fill=None, stroke=None, line_width=1.0) -> None:
        paint = self._paint(fill, stroke, line_width)
        x, y, k = cx, self.h - cy, r * _K
        path = [
            f"{_n(x + r)} {_n(y)} m",
            f"{_n(x + r)} {_n(y + k)} {_n(x + k)} {_n(y + r)} {_n(x)} {_n(y + r)} c",
            f"{_n(x - k)} {_n(y + r)} {_n(x - r)} {_n(y + k)} {_n(x - r)} {_n(y)} c",
            f"{_n(x - r)} {_n(y - k)} {_n(x - k)} {_n(y - r)} {_n(x)} {_n(y - r)} c",
            f"{_n(x + k)} {_n(y - r)} {_n(x + r)} {_n(y - k)} {_n(x + r)} {_n(y)} c", "h",
        ]
        self._op(" ".join(path) + f" {paint} Q")

    def polygon(self, points, fill=None, stroke=None, line_width=1.0, closed=True) -> None:
        paint = self._paint(fill, stroke, line_width)
        (x0, y0), rest = points[0], points[1:]
        path = [f"{_n(x0)} {_n(self.h - y0)} m"] + [f"{_n(x)} {_n(self.h - y)} l" for x, y in rest]
        if closed:
            path.append("h")
        self._op(" ".join(path) + f" {paint} Q")

    def line(self, x1, y1, x2, y2, color="#000000", line_width=1.0) -> None:
        self.polygon([(x1, y1), (x2, y2)], stroke=color, line_width=line_width, closed=False)

    def text(self, x, y, text, font="F1", size=10.0, color="#000000", align="left") -> float:
        """One line of text with its baseline at y. Returns its width."""
        w = width(text, font, size)
        if align == "right":
            x -= w
        elif align == "center":
            x -= w / 2
        r, g, b = (_n(c) for c in _rgb(color))
        self.ops.append(f"BT /{font} {_n(size)} Tf {r} {g} {b} rg {_n(x)} {_n(self.h - y)} Td ".encode("latin-1")
                        + _pdf_string(text) + b" Tj ET")
        return w

    def paragraph(self, x, y, max_width, text, font="F1", size=10.0, leading=None, color="#000000",
                  align="left") -> float:
        """Wrapped text whose first baseline is at y. Returns the y just below
        the last line (the next line's baseline)."""
        leading = leading or size * 1.4
        for line in wrap(text, font, size, max_width):
            tx = x + max_width if align == "right" else (x + max_width / 2 if align == "center" else x)
            self.text(tx, y, line, font, size, color, align)
            y += leading
        return y

    def height_of(self, max_width, text, font="F1", size=10.0, leading=None) -> float:
        return len(wrap(text, font, size, max_width)) * (leading or size * 1.4)

    def link(self, x, y, w, h, url: str) -> None:
        self.links.append((x, self.h - y - h, x + w, self.h - y, url))


class Document:
    def __init__(self, title: str = "", author: str = "", size=A4):
        self.title, self.author, self.size = title, author, size
        self.pages: list[Page] = []

    def page(self) -> Page:
        p = Page(self.size)
        self.pages.append(p)
        return p

    def to_bytes(self, now: datetime | None = None) -> bytes:
        objects: list[bytes] = []  # object n is objects[n - 1]

        def add(body: bytes) -> int:
            objects.append(body)
            return len(objects)

        catalog = add(b"")  # filled in below
        pages_id = add(b"")
        fonts = {key: add(f"<< /Type /Font /Subtype /Type1 /BaseFont /{name} /Encoding /WinAnsiEncoding >>".encode())
                 for key, name in FONTS.items()}
        font_res = b" ".join(f"/{k} {v} 0 R".encode() for k, v in fonts.items())
        kids = []
        for page in self.pages:
            stream = zlib.compress(b"\n".join(page.ops))
            content = add(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(stream) + stream + b"\nendstream")
            annots = []
            for x1, y1, x2, y2, url in page.links:
                annots.append(add(b"<< /Type /Annot /Subtype /Link /Border [0 0 0] /Rect [%s %s %s %s] "
                                  b"/A << /S /URI /URI %s >> >>" % (_n(x1).encode(), _n(y1).encode(), _n(x2).encode(),
                                                                  _n(y2).encode(), _pdf_string(url))))
            body = (b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %s %s] /Resources << /Font << %s >> >> /Contents %d 0 R"
                    % (pages_id, _n(page.w).encode(), _n(page.h).encode(), font_res, content))
            if annots:
                body += b" /Annots [" + b" ".join(b"%d 0 R" % a for a in annots) + b"]"
            kids.append(add(body + b" >>"))
        objects[pages_id - 1] = (b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids)
                                 + b"] /Count %d >>" % len(kids))
        objects[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id
        stamp = (now or datetime.now(timezone.utc)).strftime("D:%Y%m%d%H%M%SZ")
        info = add(b"<< /Title " + _pdf_string(self.title) + b" /Author " + _pdf_string(self.author)
                   + b" /Producer (Waterline Collections) /CreationDate (" + stamp.encode() + b") >>")

        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for n, body in enumerate(objects, start=1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
        out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
        out += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
            len(objects) + 1, catalog, info, xref)
        return bytes(out)
