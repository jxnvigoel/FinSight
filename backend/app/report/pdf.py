"""The investor summary as a PDF: the analysis the screens show, laid out to print or send.
Layout only. Every word and figure comes from gather(); nothing is worked out here except where a mark sits on the page."""
import io
import math
import os
import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Circle, Drawing, Line, Path, PolyLine, String
from reportlab.lib.colors import HexColor, white
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import BaseDocTemplate, CondPageBreak, Frame, KeepTogether, NextPageTemplate, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle

from app.analysis.words import _indian, show, sign
from app.report.gather import signed, spans

# The colours of the app's light theme, so the page and the screen read as one thing.
INK, MUTED, FAINT = HexColor("#16211c"), HexColor("#56655d"), HexColor("#86938b")
LINE, RULE, SUNK = HexColor("#d8e0d9"), HexColor("#b9c6bd"), HexColor("#eef2ed")
ACCENT, ACCENT_SOFT = HexColor("#0b5d45"), HexColor("#dfeee6")
RED, RED_SOFT = HexColor("#b42318"), HexColor("#fbe9e6")
AMBER, AMBER_SOFT = HexColor("#8a5a00"), HexColor("#fbf0d3")
S1, S2, S3 = HexColor("#257de0"), HexColor("#f47230"), HexColor("#00b894")     # series, always in this order
TONE = {"green": (ACCENT, ACCENT_SOFT), "yellow": (AMBER, AMBER_SOFT), "red": (RED, RED_SOFT), None: (MUTED, SUNK)}
SEVERITY = {"critical": ("Critical", RED, RED_SOFT), "high": ("High", RED, RED_SOFT), "medium": ("Medium", AMBER, AMBER_SOFT), "low": ("Low", MUTED, SUNK)}
CLAIM = {"supported": (ACCENT, ACCENT_SOFT), "close": (AMBER, AMBER_SOFT), "differs": (RED, RED_SOFT), "unchecked": (MUTED, SUNK)}
ZONE = {"flag": ("Flagged", RED, RED_SOFT), "grey": ("Grey zone", AMBER, AMBER_SOFT), "clear": ("Clear", ACCENT, ACCENT_SOFT), None: ("Not worked out", MUTED, SUNK)}
FINDING = {"supported": ACCENT, "ruled_out": MUTED, "open": AMBER}

PAGE_W, PAGE_H = A4
SIDE, TOP, BOTTOM = 48, 52, 52
W = PAGE_W - 2 * SIDE
ADVICE = "Analysis, not investment advice"
MARKED = re.compile(r"\[\[(.+?)\]\]")      # the words a rule matched, as the analysis marks them in a passage

# Fonts the system may have that can print ₹ and a true minus sign: (file, index inside a collection) for regular, bold, italic.
FAMILIES = [
    [("/System/Library/Fonts/Helvetica.ttc", 0), ("/System/Library/Fonts/Helvetica.ttc", 1), ("/System/Library/Fonts/Helvetica.ttc", 2)],
    [("/System/Library/Fonts/HelveticaNeue.ttc", 0), ("/System/Library/Fonts/HelveticaNeue.ttc", 1), ("/System/Library/Fonts/HelveticaNeue.ttc", 2)],
    [("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0), ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0), ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf", 0)],
    [("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf", 0), ("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf", 0), ("/usr/share/fonts/truetype/noto/NotoSans-Italic.ttf", 0)],
    [("C:/Windows/Fonts/segoeui.ttf", 0), ("C:/Windows/Fonts/segoeuib.ttf", 0), ("C:/Windows/Fonts/segoeuii.ttf", 0)],
    [("C:/Windows/Fonts/arial.ttf", 0), ("C:/Windows/Fonts/arialbd.ttf", 0), ("C:/Windows/Fonts/ariali.ttf", 0)],
]
NEEDED = "₹−×÷–—"
ALWAYS = {"\u2011": "-", "\u00a0": " ", "\u202f": " ", "\u2009": " ", "\ufb01": "fi", "\ufb02": "fl", "″": "\"", "\u2010": "-"}
# For the built-in font, which has neither sign: the words they stand for.
PLAIN = {"₹": "Rs ", "−": "-", "≥": ">=", "≤": "<=", "→": "to", "≈": "about "}


@dataclass(frozen=True)
class Fonts:
    reg: str
    bold: str
    ital: str
    glyphs: frozenset | None      # the characters the font can print. None for the built-in font.

    def tidy(self, text) -> str:
        """Text the font can print: a character it lacks is put in words, or left out, never shown as an empty box."""
        t = str(text)
        for a, b in ALWAYS.items():
            t = t.replace(a, b)
        if self.glyphs is None:
            for a, b in PLAIN.items():
                t = t.replace(a, b)
            return t.encode("cp1252", "ignore").decode("cp1252")
        return "".join(ch for ch in t if ord(ch) in self.glyphs or ch.isspace())


@lru_cache(maxsize=1)
def fonts() -> Fonts:
    for n, family in enumerate(FAMILIES):
        if not all(os.path.exists(p) for p, _ in family):
            continue
        try:
            faces = [TTFont(f"FinSight{n}-{kind}", p, subfontIndex=i) for kind, (p, i) in zip("RBI", family, strict=True)]
            if not all(ord(ch) in f.face.charToGlyph for f in faces[:2] for ch in NEEDED):
                continue
            for f in faces:
                pdfmetrics.registerFont(f)
            reg, bold, ital = (f.fontName for f in faces)
            pdfmetrics.registerFontFamily(reg, normal=reg, bold=bold, italic=ital, boldItalic=bold)
            return Fonts(reg, bold, ital, frozenset(faces[0].face.charToGlyph) & frozenset(faces[1].face.charToGlyph))
        except Exception:    # noqa: BLE001  a font file that will not load is skipped: the next one, or the built-in one, is used
            continue
    return Fonts("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", None)


# ---- Words on the page -----------------------------------------------------------------------------------------------

class Pen:
    """Paragraph styles and the small pieces every section is built from."""

    def __init__(self, f: Fonts):
        self.f = f
        base = dict(fontName=f.reg, textColor=INK, fontSize=9.5, leading=13.5)
        self.body = ParagraphStyle("body", **base, spaceAfter=4)
        self.tight = ParagraphStyle("tight", **base)
        self.small = ParagraphStyle("small", **{**base, "fontSize": 8, "leading": 11, "textColor": MUTED})
        self.cell = ParagraphStyle("cell", **{**base, "fontSize": 8.5, "leading": 11.5})
        self.cell_r = ParagraphStyle("cell_r", parent=self.cell, alignment=TA_RIGHT)
        self.head = ParagraphStyle("head", **{**base, "fontSize": 7.5, "leading": 10, "textColor": MUTED, "fontName": f.bold})
        self.head_r = ParagraphStyle("head_r", parent=self.head, alignment=TA_RIGHT)
        self.h1 = ParagraphStyle("h1", **{**base, "fontName": f.bold, "fontSize": 16, "leading": 20, "spaceAfter": 3})
        self.h2 = ParagraphStyle("h2", **{**base, "fontName": f.bold, "fontSize": 11, "leading": 14.5, "spaceBefore": 10, "spaceAfter": 4})
        self.lede = ParagraphStyle("lede", **{**base, "textColor": MUTED, "spaceAfter": 10})
        self.eyebrow = ParagraphStyle("eyebrow", **{**base, "fontName": f.bold, "fontSize": 7.5, "leading": 10, "textColor": MUTED})
        self.bullet = ParagraphStyle("bullet", **base, leftIndent=11, bulletIndent=1, spaceAfter=3)

    def t(self, text) -> str:
        return escape(self.f.tidy(text))

    def p(self, text, style=None) -> Paragraph:
        return Paragraph(self.t(text), style or self.body)

    def rich(self, markup: str, style=None) -> Paragraph:
        """For text that already carries <b> or <font>: the caller has escaped the words inside."""
        return Paragraph(markup, style or self.body)

    def bullets(self, lines: list[str], style=None) -> list[Paragraph]:
        return [Paragraph(self.t(x), style or self.bullet, bulletText="–") for x in lines]

    def chip(self, word: str, ink, soft, width: float = 54) -> Table:
        """A status as a word on a tint. Never colour alone."""
        st = ParagraphStyle("chip", fontName=self.f.bold, fontSize=7.5, leading=9.5, textColor=ink, alignment=1)
        t = Table([[Paragraph(self.t(word), st)]], colWidths=[width])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), soft), ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
                               ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3), ("ROUNDEDCORNERS", [5, 5, 5, 5])]))
        t.hAlign = "LEFT"
        return t

    def title(self, text: str, lede: str | None = None) -> list:
        out = [Paragraph(self.t(text), self.h1), Table([[""]], colWidths=[W], rowHeights=[1.2], style=TableStyle([("LINEABOVE", (0, 0), (-1, 0), 1.2, INK)]))]
        out.append(Paragraph(self.t(lede), self.lede) if lede else Spacer(1, 8))
        return out


def grid(rows: list[list], widths: list[float], *, header: bool = True, extra: list | None = None, pad: float = 4) -> Table:
    """A plain table: a ruled heading row, hairlines between rows, no boxes."""
    t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    style = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), pad), ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
             ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5), ("LINEBELOW", (0, 0), (-1, -2), 0.4, LINE)]
    if header:
        style += [("LINEBELOW", (0, 0), (-1, 0), 0.8, RULE), ("VALIGN", (0, 0), (-1, 0), "BOTTOM")]
    t.setStyle(TableStyle(style + (extra or [])))
    return t


# ---- Charts ------------------------------------------------------------------------------------------------------------
# One measure a chart, one axis, thin marks. A print has no hover, so every bar carries its figure and every line is named at its end.

def ticks(lo: float, hi: float, n: int = 4) -> list[float]:
    """Round values that cover lo..hi in about n steps."""
    if hi <= lo:
        hi = lo + (abs(lo) or 1)
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw * 0.999)
    v, out = math.floor(lo / step + 1e-9) * step, []
    while True:
        out.append(round(v, 10))
        if v >= hi - step * 1e-9:
            return out
        v += step


def compact(values: list[float | None], cur: str | None) -> tuple[str, object]:
    """The unit a chart of money is counted in, picked so that the figure on each bar stays short: (its name, a function that writes a value in it)."""
    top = max((abs(v) for v in values if v is not None), default=0)
    mark = sign(cur).strip()
    if cur == "INR":
        if top >= 1e12:
            return f"{mark} lakh crore", lambda v: brackets(f"{abs(v) / 1e12:.2f}", v)
        return f"{mark} crore", lambda v: brackets(_indian(round(abs(v) / 1e7)) if top >= 1e9 else f"{abs(v) / 1e7:.1f}", v)
    if top >= 1e10:
        return f"{mark} billion", lambda v: brackets(f"{abs(v) / 1e9:,.1f}", v)
    if top >= 1e6:
        return f"{mark} million", lambda v: brackets(f"{abs(v) / 1e6:,.0f}" if top >= 1e8 else f"{abs(v) / 1e6:,.1f}", v)
    return mark, lambda v: brackets(f"{abs(v):,.0f}", v)


def brackets(text: str, v: float) -> str:
    return f"({text})" if v < 0 and text.strip("0.,") else text


def year_label(year: int, room: float) -> str:
    """FY2024 where there is room for it, FY24 where the years stand close."""
    return f"FY{year}" if room >= 31 else f"FY{year % 100:02d}"


def bar(x: float, y0: float, w: float, h: float, color, r: float = 2) -> Path:
    """One bar from the baseline, with its far end rounded."""
    r, s = min(r, abs(h), w / 2), (1 if h >= 0 else -1)
    k = r * 0.45
    p = Path(fillColor=color, strokeColor=None)
    p.moveTo(x, y0)
    p.lineTo(x, y0 + h - s * r)
    p.curveTo(x, y0 + h - s * k, x + k, y0 + h, x + r, y0 + h)
    p.lineTo(x + w - r, y0 + h)
    p.curveTo(x + w - k, y0 + h, x + w, y0 + h - s * k, x + w, y0 + h - s * r)
    p.lineTo(x + w, y0)
    p.closePath()
    return p


def heading(d: Drawing, f: Fonts, title: str, sub: str | None) -> None:
    d.add(String(0, d.height - 9, f.tidy(title), fontName=f.bold, fontSize=9, fillColor=INK))
    if sub:
        d.add(String(0, d.height - 19.5, f.tidy(sub), fontName=f.reg, fontSize=7, fillColor=MUTED))


def bar_chart(f: Fonts, title: str, points: list[tuple[int, float | None]], cur: str | None, w: float, h: float, color=S1) -> Drawing:
    """One amount over the years. The figure stands on every bar, so there is no axis to read across to."""
    d = Drawing(w, h)
    sub, text_of = compact([v for _, v in points], cur)
    heading(d, f, title, sub)
    vals = [v for _, v in points if v is not None]
    if not vals:
        d.add(String(0, h / 2 - 8, "Not in the uploaded reports", fontName=f.reg, fontSize=8, fillColor=FAINT))
        return d
    hi, lo = max(*vals, 0), min(*vals, 0)
    span, room = (hi - lo) or 1, 11                                  # room: the height a figure above or below a bar needs
    top, bottom = h - 30, 13
    usable = top - bottom - room * ((hi > 0) + (lo < 0))
    y0 = bottom + (room if lo < 0 else 0) + usable * (-lo / span)    # the zero line
    slot = w / len(points)
    bw = min(30, slot * 0.58)
    widest = max(pdfmetrics.stringWidth(f.tidy(text_of(v)), f.reg, 7.5) for v in vals)
    size_pt = 7.5 if widest <= slot - 2 else 6.5
    # Where even the smaller figures would run into each other, only the first, the last, the highest and the lowest are written.
    crowded = widest * size_pt / 7.5 > slot - 1
    named = {0, len(points) - 1, *(i for i, (_, v) in enumerate(points) if v is not None and v in (max(vals), min(vals)))}
    for i, (year, v) in enumerate(points):
        cx = slot * (i + 0.5)
        d.add(String(cx, 1.5, year_label(year, slot), textAnchor="middle", fontName=f.reg, fontSize=7, fillColor=MUTED))
        if v is None:
            d.add(String(cx, y0 + 3.5, "—", textAnchor="middle", fontName=f.reg, fontSize=7.5, fillColor=FAINT))
            continue
        size = usable * abs(v) / span
        d.add(bar(cx - bw / 2, y0, bw, size if v >= 0 else -size, color))
        if not crowded or i in named:
            d.add(String(cx, y0 + size + 3.5 if v >= 0 else y0 - size - 9, f.tidy(text_of(v)), textAnchor="middle", fontName=f.reg, fontSize=size_pt, fillColor=INK))
    d.add(Line(0, y0, w, y0, strokeColor=RULE, strokeWidth=0.6))
    return d


def line_chart(f: Fonts, title: str, sub: str | None, series: list[tuple[str, list[tuple[int, float | None]], object]], w: float, h: float) -> Drawing:
    """Shares over the years. Each line is named at its right end, with its latest value."""
    d = Drawing(w, h)
    heading(d, f, title, sub)
    series = [(name, pts, color) for name, pts, color in series if any(v is not None for _, v in pts)]
    if not series:
        d.add(String(0, h / 2 - 8, "Not in the uploaded reports", fontName=f.reg, fontSize=8, fillColor=FAINT))
        return d
    years = [y for y, _ in series[0][1]]
    vals = [v for _, pts, _ in series for _, v in pts if v is not None]
    lo, hi = min(vals), max(vals)
    marks = ticks(0 if 0 <= lo < hi * 0.6 or lo == hi else lo, hi)
    lo, hi = marks[0], marks[-1]
    ends = [(name, next(v for _, v in reversed(pts) if v is not None), color) for name, pts, color in series]
    label_w = max(pdfmetrics.stringWidth(f.tidy(f"{name}  {show(v, 'pct', None)}"), f.reg, 7.5) for name, v, _ in ends) + 16
    left, right, top, bottom = 26, w - label_w, h - 30, 15
    at_y = lambda v: bottom + (top - bottom) * (v - lo) / ((hi - lo) or 1)                       # noqa: E731
    at_x = lambda i: (left + right) / 2 if len(years) == 1 else left + 8 + (right - left - 16) * i / (len(years) - 1)   # noqa: E731
    for m in marks:
        d.add(Line(left, at_y(m), right, at_y(m), strokeColor=RULE if m == 0 else LINE, strokeWidth=0.6 if m == 0 else 0.4))
        d.add(String(left - 4, at_y(m) - 2.5, f.tidy(f"{m * 100:.0f}%" if abs(marks[1] - marks[0]) >= 0.01 else f"{m * 100:.1f}%"), textAnchor="end", fontName=f.reg, fontSize=7, fillColor=MUTED))
    for i, year in enumerate(years):
        d.add(String(at_x(i), 2, year_label(year, (right - left - 16) / max(len(years) - 1, 1)), textAnchor="middle", fontName=f.reg, fontSize=7, fillColor=MUTED))
    for _, pts, color in series:
        run: list[float] = []
        for i, (_, v) in enumerate(pts):
            if v is None:                                           # a gap stays a gap: the line is not drawn across a year that is not there
                if len(run) >= 4:
                    d.add(PolyLine(run, strokeColor=color, strokeWidth=1.5, strokeLineJoin=1, strokeLineCap=1))
                run = []
            else:
                run += [at_x(i), at_y(v)]
        if len(run) >= 4:
            d.add(PolyLine(run, strokeColor=color, strokeWidth=1.5, strokeLineJoin=1, strokeLineCap=1))
        for i, (_, v) in enumerate(pts):
            if v is not None:
                d.add(Circle(at_x(i), at_y(v), 2.5, fillColor=color, strokeColor=white, strokeWidth=1))
    # Names at the line ends, moved apart where two lines finish close together.
    spots = sorted(([at_y(v), name, v, color] for name, v, color in ends), key=lambda s: s[0])
    for a, b in zip(spots, spots[1:], strict=False):
        if b[0] - a[0] < 10:
            b[0] = a[0] + 10
    over = spots[-1][0] - top if spots else 0
    for s in spots if over > 0 else []:
        s[0] -= over
    for y, name, v, color in spots:
        d.add(Line(right + 5, y, right + 12, y, strokeColor=color, strokeWidth=1.5, strokeLineCap=1))
        d.add(String(right + 15, y - 2.6, f.tidy(f"{name}  {show(v, 'pct', None)}"), fontName=f.reg, fontSize=7.5, fillColor=INK))
    return d


# ---- The sections --------------------------------------------------------------------------------------------------------

def long_date(iso: str | None) -> str | None:
    try:
        return date.fromisoformat(iso).strftime("%-d %B %Y") if iso else None
    except ValueError:
        return None


def delta(now: float | None, before: float | None, unit: str, year: int) -> str:
    """How the latest year stands against the one before, for the line under a headline figure."""
    if now is None or before is None:
        return ""
    if unit == "pct":
        return f"{signed((now - before) * 100)} points on FY{year}"
    if before > 0 and now > 0:
        return f"{signed((now / before - 1) * 100)}% on FY{year}"
    return ""


def cover(g: dict, pen: Pen) -> list:
    f, year = pen.f, g["year"]
    place = {"IN": "India", "US": "United States"}.get(g["country"] or "", g["country"] or "")
    scope = f"{(g['scope'] or '').capitalize()} accounts" if g["scope"] else ""
    ended = long_date(g["period_end"])
    size = 30 if len(g["company"]) <= 34 else 24 if len(g["company"]) <= 60 else 18       # a long name is set smaller, so the cover stays one page
    big = ParagraphStyle("big", fontName=f.bold, fontSize=size, leading=size * 1.17, textColor=INK, spaceAfter=10)
    sub = ParagraphStyle("sub", fontName=f.reg, fontSize=12, leading=17, textColor=MUTED)
    out: list = [Spacer(1, 104), Paragraph("INVESTOR SUMMARY", ParagraphStyle("eb", parent=pen.eyebrow, fontSize=9, leading=12, textColor=ACCENT, spaceAfter=10)),
                 Paragraph(pen.t(g["company"]), big),
                 Paragraph(pen.t(" · ".join(x for x in (f"FY{year}", scope, place, g["currency"]) if x)), sub)]
    if ended:
        out.append(Paragraph(pen.t(f"Year ended {ended}"), sub))
    out.append(Spacer(1, 34))

    # Four figures that place the company at a glance.
    s = g["series"]

    def last_two(code: str) -> tuple[float | None, float | None, int | None]:
        pts = dict(s[code]["points"])
        return pts.get(year), pts.get(year - 1), year - 1 if year - 1 in pts else None

    tiles = []
    for code, label in (("revenue", "Revenue"), ("pat", "Net profit"), ("ebitda_margin", "EBITDA margin"), ("net_debt", "Net debt")):
        now, before, prev = last_two(code)
        unit = s[code]["unit"]
        if code == "net_debt" and now is not None and now < 0:
            label, text, note = "Net cash", show(-now, "money", g["currency"]), "More cash and liquid investments than debt"
        elif code == "pat" and now is not None and now < 0:
            label, text, note = "Net loss", show(-now, "money", g["currency"]), ""
        else:
            text = "—" if now is None else show(now, unit, g["currency"])
            note = delta(now, before, unit, prev) if prev and code != "net_debt" else ""
        tiles.append([Paragraph(pen.t(label.upper()), pen.eyebrow),
                      Paragraph(pen.t(text), ParagraphStyle("num", fontName=f.bold, fontSize=15, leading=19, textColor=INK)),
                      Paragraph(pen.t(note), pen.small)])
    t = Table([[cell for cell in tiles]], colWidths=[W / 4] * 4)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEABOVE", (0, 0), (-1, 0), 1.2, INK), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
                           ("TOPPADDING", (0, 0), (-1, -1), 10), ("BOTTOMPADDING", (0, 0), (-1, -1), 10), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 8)]))
    out += [t, Spacer(1, 26)]

    h = g["health"]
    if h:
        ink, soft = TONE[h["rating"]]
        verdict = Table([[pen.chip(f"{h['word']} · {h['label']}", ink, soft, 92), Paragraph(pen.t(h["headline"]), pen.tight)]], colWidths=[104, W - 104])
        verdict.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0)]))
        out += [verdict, Spacer(1, 26)]

    note = Table([[Paragraph(f"<b>{pen.t(ADVICE)}.</b> " + pen.t(
        "This report sets out what the company's own published accounts show. It is worked out by fixed rules and arithmetic from the reports that were uploaded: "
        "no AI wrote any figure or sentence in it. It does not say whether to buy, hold or sell anything, and it cannot see what the reports leave out."), pen.tight)]], colWidths=[W])
    note.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), SUNK), ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                              ("TOPPADDING", (0, 0), (-1, -1), 10), ("BOTTOMPADDING", (0, 0), (-1, -1), 11), ("LINEBEFORE", (0, 0), (0, -1), 2.5, ACCENT)]))
    out += [note, Spacer(1, 14), Paragraph(pen.t(f"Made on {g['made']} with FinSight, on this computer."), pen.small), Spacer(1, 40)]
    inside = [("Summary", "The health card and the key takeaways"), ("Financial performance", "Sales, profit and margins over the years"),
              ("Balance sheet and cash", "Cash brought in, debt, and the ability to pay"), ("Ratios", "Every ratio, with the sum behind it"),
              ("Red flags", "What the checks raised, and where each one leads"), ("What management says", "Its statements, held against the accounts"),
              ("What if", f"FY{year} reworked under a few strains"), ("Sources", "The files and pages behind every figure")]
    half = (len(inside) + 1) // 2
    line = lambda item: Paragraph(f"<b>{pen.t(item[0])}</b><br/><font color='#56655d'>{pen.t(item[1])}</font>", ParagraphStyle("in", parent=pen.small, textColor=INK, leading=11.5))   # noqa: E731
    contents = Table([[line(inside[i]), line(inside[i + half]) if i + half < len(inside) else ""] for i in range(half)], colWidths=[W / 2, W / 2])
    contents.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("LINEABOVE", (0, 0), (-1, 0), 0.4, LINE)]))
    out += [Paragraph("IN THIS REPORT", ParagraphStyle("in_eb", parent=pen.eyebrow, spaceAfter=6)), contents]
    return out


def summary(g: dict, pen: Pen) -> list:
    out = pen.title("Summary", "The health card rates five areas by fixed rules. The takeaways are plain facts the figures support.")
    h = g["health"]
    if h:
        rows = [[Paragraph("AREA", pen.head), Paragraph("RATING", pen.head), Paragraph("WHAT THE FIGURES SHOW", pen.head), Paragraph("THE NUMBERS", pen.head)]]
        for a in h["areas"]:
            ink, soft = TONE[a["rating"]]
            facts = "<br/>".join(f"{pen.t(label)}: <b>{pen.t(text)}</b>" for label, text in a["facts"][:4])
            rows.append([Paragraph(f"<b>{pen.t(a['name'])}</b>", pen.cell), pen.chip(a["word"], ink, soft, 50), Paragraph(pen.t(a["headline"]), pen.cell),
                         Paragraph(facts, ParagraphStyle("facts", parent=pen.cell, textColor=MUTED, fontSize=8, leading=11))])
        out += [grid(rows, [62, 62, W - 62 - 62 - 150, 150], pad=6), Spacer(1, 4),
                Paragraph(pen.t(f"Rated on FY{h['window'][0]} to FY{h['window'][-1]}." if len(h["window"]) > 1 else f"Rated on FY{h['window'][0]} alone: one year shows a level, not a direction."), pen.small)]
    if g["takeaways"]:
        out += [Paragraph("Key takeaways", pen.h2), *pen.bullets([t["text"] for t in g["takeaways"]])]
    for sec in g["sections"]:
        if sec["lines"]:
            out.append(KeepTogether([Paragraph(pen.t(sec["title"]), pen.h2), *pen.bullets(sec["lines"])]))
    return out


def figures_table(g: dict, pen: Pen, rows: list[dict], first: str, bold: set[str] = frozenset()) -> Table:
    years = g["years"]
    wide = min(74, (W - 150) / len(years))
    data = [[Paragraph(pen.t(first), pen.head), *[Paragraph(f"FY{y}", pen.head_r) for y in years]]]
    for r in rows:
        name = f"<b>{pen.t(r['name'])}</b>" if r["code"] in bold else pen.t(r["name"])
        data.append([Paragraph(name, pen.cell), *[Paragraph(pen.t(c), pen.cell_r) for c in r["cells"]]])
    return grid(data, [W - wide * len(years), *[wide] * len(years)])


def performance(g: dict, pen: Pen) -> list:
    f, s, cur = pen.f, g["series"], g["currency"]
    third = (W - 28) / 3
    charts = Table([[bar_chart(f, s[c]["name"], s[c]["points"], cur, third, 132, S1) for c in ("revenue", "ebitda", "pat")]], colWidths=[third + 14, third + 14, third])
    charts.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    half = (W - 24) / 2
    lines = Table([[line_chart(f, "Margins", "Share of each unit of sales that is left", [(s[c]["name"], s[c]["points"], col) for c, col in (("gross_margin", S1), ("ebitda_margin", S2), ("net_margin", S3))], half, 150),
                    line_chart(f, "Returns", "Profit earned on the money put in", [("On equity", s["roe"]["points"], S1), ("On capital employed", s["roce"]["points"], S2)], half, 150)]],
                  colWidths=[half + 24, half])
    lines.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return [*pen.title("Financial performance", "Sales, profit and what is left of each unit of sales."),
            charts, Spacer(1, 16), lines, Spacer(1, 12),
            Paragraph("The figures", pen.h2), figures_table(g, pen, g["table"][:3] + g["margins"], f"Amounts in {g['unit']}", {"revenue", "pat"}),
            Spacer(1, 4), Paragraph(pen.t("A figure in brackets is negative. A dash means the uploaded reports do not show it."), pen.small)]


def balance(g: dict, pen: Pen) -> list:
    f, s, cur = pen.f, g["series"], g["currency"]
    quarter = (W - 36) / 4
    charts = Table([[bar_chart(f, name, s[c]["points"], cur, quarter, 126, col)
                     for c, name, col in (("cfo", "Cash from operations", S3), ("fcf", "Free cash flow", S3), ("total_debt", "Total debt", S2), ("net_debt", "Net debt", S2))]],
                   colWidths=[quarter + 12] * 3 + [quarter])
    charts.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    by = {r["code"]: r for grp in g["groups"] for r in grp["ratios"]}
    keep = [by[c] for c in ("current_ratio", "quick_ratio", "debt_equity", "net_debt_ebitda", "interest_cover", "cash_conversion", "fcf_margin") if c in by]
    return [*pen.title("Balance sheet and cash", "Cash the business brings in, what it owes, and how easily it can pay."),
            charts, Spacer(1, 6),
            Paragraph(pen.t("Net debt is borrowings less cash and liquid investments. A bar below the line means more cash than debt, or cash going out."), pen.small), Spacer(1, 8),
            Paragraph("The figures", pen.h2), figures_table(g, pen, g["table"][3:], f"Amounts in {g['unit']}"),
            Paragraph("Can it pay?", pen.h2), figures_table(g, pen, keep, "Measure")]


def ratios(g: dict, pen: Pen) -> list:
    out = pen.title("Ratios", "Every ratio FinSight works out, with the sum behind it. Words in place of a figure say why there is none.")
    years = g["years"]
    wide = min(62, (W - 250) / len(years))
    for grp in g["groups"]:
        rows = [[Paragraph(pen.t(grp["name"].upper()), pen.head), Paragraph("HOW IT IS WORKED OUT", pen.head), *[Paragraph(f"FY{y}", pen.head_r) for y in years]]]
        for r in grp["ratios"]:
            rows.append([Paragraph(pen.t(r["name"]), pen.cell), Paragraph(pen.t(r["formula"]), ParagraphStyle("formula", parent=pen.cell, textColor=MUTED, fontSize=7.5, leading=10)),
                         *[Paragraph(pen.t(c), pen.cell_r if r["values"][i] is not None else ParagraphStyle("na", parent=pen.cell_r, textColor=MUTED, fontSize=7.5, leading=10))
                           for i, c in enumerate(r["cells"])]])
        name_w = (W - wide * len(years)) * 0.42
        out += [grid(rows, [name_w, W - wide * len(years) - name_w, *[wide] * len(years)]), Spacer(1, 12)]
    return out


def ruled(rows: list, color, width: float = W) -> Table:
    """Paragraphs behind a coloured rule on the left. One row each, so a long block can run on to the next page."""
    t = Table([["", r] for r in rows], colWidths=[9, width - 9])
    t.setStyle(TableStyle([("LINEBEFORE", (0, 0), (0, -1), 2.5, color), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                           ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return t


def cited(pen: Pen, pages: list[dict]) -> str:
    by: dict[str, list[int]] = {}
    for p in pages:
        by.setdefault(p["file"], []).append(p["page"])
    return "; ".join(f"{pen.t(name)}, page {spans(sorted(set(nos)))}" for name, nos in by.items())


def red_flags(g: dict, pen: Pen) -> list:
    fl = g["flags"]
    n = len(fl["raised"])
    out = pen.title("Red flags", f"{n} of {fl['checked']} checks raised a flag. A flag is a reason to read further, not proof of a problem. "
                                 "Each one is then followed to its likely causes, by rule.")
    if not n:
        out.append(Paragraph(pen.t("No check raised a flag on these figures."), pen.body))
    for x in fl["raised"]:
        word, ink, soft = SEVERITY.get(x["severity"] or "low", SEVERITY["low"])
        head = Table([[pen.chip(word, ink, soft, 50), Paragraph(f"<b>{pen.t(x['title'])}</b>", ParagraphStyle("ft", parent=pen.tight, fontSize=10.5, leading=14))]], colWidths=[60, W - 69])
        head.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 1), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        rows: list = [head, Paragraph(pen.t(x["summary"]), pen.tight)]
        if x["numbers"]:
            rows.append(Paragraph(" &nbsp;·&nbsp; ".join(f"{pen.t(label)}: <b>{pen.t(text)}</b>" for label, text in x["numbers"][:5]), pen.small))
        rows.append(Paragraph(f"<b>Why it matters.</b> {pen.t(x['why'])}", pen.tight))
        if x["pages"]:
            for p in x["pages"][:2]:
                if p.get("snippet"):
                    words = MARKED.sub(r"<b>\1</b>", pen.t(re.sub(r"\s+", " ", p["snippet"]).strip()[:330])).replace("[[", "").replace("]]", "")
                    rows.append(Paragraph(f"“{words}” <font color='#56655d'>({pen.t(p['file'])}, page {p['page']})</font>",
                                          ParagraphStyle("quote", parent=pen.tight, leftIndent=8, fontSize=8.5, leading=12)))
        case = x["case"]
        if case:
            rows.append(Paragraph(f"<b>Looked into: {pen.t(case['question'])}</b>", pen.tight))
            for fd in case["findings"]:
                tone = FINDING[fd["status"]].hexval().replace("0x", "#")
                seen = f" <font color='#56655d'>({cited(pen, fd['pages'])})</font>" if fd["pages"] else ""
                rows.append(Paragraph(f"<font color='{tone}'><b>{pen.t(fd['word'])}.</b></font> <b>{pen.t(fd['title'])}.</b> {pen.t(fd['summary'])}" + (f" {pen.t(fd['read'])}" if fd["read"] else "") + seen,
                                      ParagraphStyle("finding", parent=pen.tight, leftIndent=8, fontSize=9, leading=12.5)))
            rows.append(Paragraph(f"<b>Where that leaves it.</b> {pen.t(case['verdict'])}", pen.tight))
        rows.append(Paragraph(f"<b>What to check next.</b> {pen.t(x['check'])}", pen.tight))
        out += [CondPageBreak(96), ruled(rows, ink), Spacer(1, 12)]

    if g["screens"]:
        rows = [[Paragraph("SCORE", pen.head), Paragraph("VALUE", pen.head_r), Paragraph("READS AS", pen.head), Paragraph("WHAT IT MEANS", pen.head)]]
        for x in g["screens"]:
            word, ink, soft = ZONE[x["zone"] if x["value"] is not None else None]
            rows.append([Paragraph(f"<b>{pen.t(x['name'])}</b>", pen.cell), Paragraph(pen.t(x["value"] or "—"), pen.cell_r), pen.chip(word, ink, soft, 64),
                         Paragraph(pen.t(x["na_reason"] or x["verdict"]) + f"<br/><font color='#56655d' size='7.5'>{pen.t(x['caveat'])}</font>", pen.cell)])
        out.append(KeepTogether([Paragraph("Two published scores", pen.h2), grid(rows, [100, 44, 78, W - 222], pad=5)]))
    if fl["clear"]:
        out.append(KeepTogether([Paragraph("Checks that raised nothing", pen.h2), Paragraph(pen.t("; ".join(fl["clear"]) + "."), pen.body)]))
    if fl["skipped"]:
        out.append(Paragraph("Checks that could not be run", pen.h2))
        out += [Paragraph(f"<b>{pen.t(title)}.</b> {pen.t(why)}", pen.bullet, bulletText="–") for title, why in fl["skipped"]]
    return out


def claims(g: dict, pen: Pen) -> list:
    c = g["claims"]
    out = pen.title("What management says", "Statements in the report's own narrative that carry a number, each held against the figure in the accounts. Found and checked by rule.")
    out.append(Paragraph(pen.t(c["headline"]), pen.body))
    if not c["rows"]:
        return out
    rows = [[Paragraph("CHECK", pen.head), Paragraph("WHAT WAS SAID", pen.head), Paragraph("IN THE ACCOUNTS", pen.head)]]
    for r in c["rows"]:
        ink, soft = CLAIM[r["status"]]
        quote = MARKED.sub(r"<b>\1</b>", pen.t(r["quote"]))
        said = f"“{quote}”<br/><font color='#56655d' size='7.5'>{pen.t(r['file'] or '')}, page {r['page']}</font>"
        found = "<br/>".join(x for x in (f"<b>{pen.t(r['found'])}</b>" if r["found"] else "", pen.t(r["note"]) if r["note"] else "") if x)
        rows.append([pen.chip(r["word"], ink, soft, 62), Paragraph(said, pen.cell), Paragraph(found or "—", pen.cell)])
    out += [Spacer(1, 4), grid(rows, [74, W - 74 - 150, 150], pad=6)]
    if c["total"] > len(c["rows"]):
        out.append(Paragraph(pen.t(f"{c['total'] - len(c['rows'])} more statements matched the accounts and are left out here. The Claims tab lists them all."), pen.small))
    out.append(Paragraph(pen.t(f"{c['pages_read']} narrative pages of the FY{g['year']} report were read for this."), pen.small))
    return out


def what_if(g: dict, pen: Pen) -> list:
    w = g["whatif"]
    out = pen.title("What if", f"FY{w['year']} worked out again after one change, by fixed rules. It shows the direction and rough size of an effect. It is not a forecast.")
    if not w["ready"] or not w["cases"]:
        out.append(Paragraph(pen.t(w["reason"] or "No standard case fits the lines these accounts show."), pen.body))
        return out
    cases = w["cases"][:5]
    for c in cases:
        out.append(Paragraph(f"<b>{pen.t(c['name'])}</b> <font color='#56655d'>({pen.t(c['says'])})</font>. {pen.t(c['summary'])}", pen.bullet, bulletText="–"))
    wide = min(84, (W - 118) / (len(cases) + 1))
    rows = [[Paragraph("MEASURE", pen.head), Paragraph("NOW", pen.head_r), *[Paragraph(pen.t(c["name"].upper()), pen.head_r) for c in cases]]]
    for i, first in enumerate(cases[0]["rows"]):
        cells = []
        for c in cases:
            r = c["rows"][i]
            tone = "#16211c" if not r["moved"] or r["good"] is None else "#0b5d45" if r["good"] else "#b42318"
            word = "" if not r["moved"] or r["good"] is None else " better" if r["good"] else " worse"
            cells.append(Paragraph(f"<b>{pen.t(r['after'])}</b><br/><font color='{tone}' size='7'>{pen.t(r['change'] or '')}{word}</font>" if r["moved"] else f"<font color='#56655d'>{pen.t(r['after'])}</font>", pen.cell_r))
        rows.append([Paragraph(pen.t(first["name"]), pen.cell), Paragraph(pen.t(first["now"]), ParagraphStyle("now", parent=pen.cell_r, textColor=MUTED)), *cells])
    small_r = ParagraphStyle("small_r", parent=pen.cell_r, fontSize=7.5, leading=10)
    rows.append([Paragraph("Flags it would raise", pen.cell), "", *[Paragraph(pen.t("; ".join(c["flags_on"]) or "None"), small_r) for c in cases]])
    rows.append([Paragraph("Flags it would clear", pen.cell), "", *[Paragraph(pen.t("; ".join(c["flags_off"]) or "None"), small_r) for c in cases]])
    out += [Spacer(1, 6), grid(rows, [W - wide * (len(cases) + 1), *[wide] * (len(cases) + 1)])]
    notes = list(dict.fromkeys(n for c in cases for n in c["notes"]))
    out += [Spacer(1, 4), *[Paragraph(pen.t(n), pen.small) for n in notes]]
    out += [Paragraph("What the model assumes", pen.h2), *pen.bullets(w.get("assumptions", []), ParagraphStyle("as", parent=pen.bullet, fontSize=8.5, leading=12, textColor=MUTED))]
    return out


def sources(g: dict, pen: Pen) -> list:
    out = pen.title("Sources", "Every figure in this report was read from these files, and every passage quoted is on the page named beside it.")
    rows = [[Paragraph("FILE", pen.head), Paragraph("YEAR", pen.head), Paragraph("STATEMENTS READ FROM", pen.head), Paragraph("PAGES CITED IN THIS REPORT", pen.head)]]
    for d in g["sources"]:
        where = ("Its sheets" if d["kind"] == "spreadsheet" else f"Pages {spans(d['statements'])}") if d["statements"] or d["kind"] == "spreadsheet" else "—"
        rows.append([Paragraph(f"<b>{pen.t(d['file'])}</b><br/><font color='#56655d' size='7.5'>{d['pages']} pages</font>" if d["kind"] != "spreadsheet" else f"<b>{pen.t(d['file'])}</b>", pen.cell),
                     Paragraph(f"FY{d['year']}" if d["year"] else "—", pen.cell), Paragraph(pen.t(where), pen.cell), Paragraph(pen.t(spans(d["cited"]) or "—"), pen.cell)])
    out.append(grid(rows, [170, 44, 130, W - 344], pad=5))
    out += [Paragraph("How this report was made", pen.h2),
            *pen.bullets([
                "The statements were read from the files above, line by line. Each figure keeps a link to the cell it was read from, and FinSight's own arithmetic checks (do the totals add up, does the balance sheet balance) are shown on the Figures tab.",
                f"These are the {g['scope'] or 'reported'} accounts. A year with no report of its own is read from the comparative column of the next year's report.",
                "Ratios, the health card, red flags, the investigation of each flag, the check of management's statements and the what-if cases are all fixed rules and arithmetic. The same figures always give the same report.",
                "No AI wrote or changed anything here. Where the app uses AI (a second reading of scanned pages, the plain-words description of the business, answers to questions), it says so on screen and logs what was sent.",
                ADVICE + ". It describes the accounts; it does not recommend buying, holding or selling anything.",
            ], ParagraphStyle("how", parent=pen.bullet, fontSize=9, leading=12.5))]
    return out


# ---- The document ----------------------------------------------------------------------------------------------------

def build(g: dict) -> bytes:
    """The whole report. `g` is what gather() returned for a company that has figures."""
    if not g.get("ready"):
        raise ValueError(g.get("reason") or "There are no figures for this company yet.")
    f = fonts()
    pen = Pen(f)
    buf = io.BytesIO()
    title = f"{g['company']}: investor summary, FY{g['year']}"
    doc = BaseDocTemplate(buf, pagesize=A4, leftMargin=SIDE, rightMargin=SIDE, topMargin=TOP, bottomMargin=BOTTOM, title=f.tidy(title), author="FinSight",
                          subject=ADVICE, creator="FinSight")

    def first(canvas, _doc) -> None:
        canvas.saveState()
        canvas.setFillColor(ACCENT)
        canvas.rect(0, PAGE_H - 10, PAGE_W, 10, stroke=0, fill=1)
        canvas.setFont(f.bold, 11)
        canvas.setFillColor(ACCENT)
        canvas.drawString(SIDE, PAGE_H - 46, "FinSight")
        canvas.restoreState()

    def later(canvas, _doc) -> None:
        canvas.saveState()
        canvas.setStrokeColor(LINE)
        canvas.setLineWidth(0.5)
        canvas.line(SIDE, BOTTOM - 14, PAGE_W - SIDE, BOTTOM - 14)
        canvas.setFont(f.reg, 7.5)
        canvas.setFillColor(MUTED)
        right = f"{ADVICE}  ·  Page {canvas.getPageNumber()}"
        room = W - pdfmetrics.stringWidth(right, f.reg, 7.5) - 18
        left = f.tidy(f"{g['company']} · FY{g['year']}" + (f" · {g['scope'].capitalize()}" if g["scope"] else ""))
        while pdfmetrics.stringWidth(left, f.reg, 7.5) > room and len(left) > 8:      # a very long name gives way to the page number, never runs under it
            left = left[:-2].rstrip() + "…"
        canvas.drawString(SIDE, BOTTOM - 26, left)
        canvas.drawRightString(PAGE_W - SIDE, BOTTOM - 26, right)
        canvas.restoreState()

    frame = lambda name: Frame(SIDE, BOTTOM, W, PAGE_H - TOP - BOTTOM, id=name, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)   # noqa: E731
    doc.addPageTemplates([PageTemplate(id="cover", frames=[frame("cover")], onPage=first), PageTemplate(id="body", frames=[frame("body")], onPageEnd=later)])      # the foot is drawn last, so the page reads top to bottom when copied or read aloud

    story: list = [*cover(g, pen), NextPageTemplate("body"), PageBreak()]
    for part in (summary, performance, balance, ratios):
        story += [*part(g, pen), PageBreak()]
    for n, part in enumerate((red_flags, claims, what_if, sources)):
        story += [*([CondPageBreak(250), Spacer(1, 26)] if n else []), *part(g, pen)]
    doc.build(story)
    return buf.getvalue()
