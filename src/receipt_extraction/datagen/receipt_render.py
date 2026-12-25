"""Draw a ReceiptSpec as a clean document image: a narrow thermal receipt or an A4 invoice.

Fonts are the bundled DejaVu files (free licence, see fonts/DEJAVU-LICENSE), so a render looks the
same on every machine and covers Vietnamese, € and ₫.
"""

from __future__ import annotations

from decimal import Decimal
from functools import cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from receipt_extraction.datagen.receipt_spec import LOCALES, ReceiptSpec

FONTS = Path(__file__).parent / "fonts"
INK = (25, 25, 25)


@cache
def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / name), size)


def format_money(value: Decimal, currency: str, symbol: bool = True) -> str:
    if currency == "VND":
        text = f"{value:,.0f}".replace(",", ".")
        return f"{text}đ" if symbol else text
    if currency == "EUR":
        text = f"{value:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")
        return f"{text} €" if symbol else text
    text = f"{value:,.2f}"
    return f"{'£' if currency == 'GBP' else '$'}{text}" if symbol else text


def format_date(spec: ReceiptSpec) -> str:
    assert spec.issued is not None
    d = spec.issued
    style = LOCALES[spec.locale]["date_style"]
    if style == "mdy_slash":
        return f"{d.month:02d}/{d.day:02d}/{d.year}"
    if style == "dmy_dot":
        return f"{d.day:02d}.{d.month:02d}.{d.year}"
    return f"{d.day:02d}/{d.month:02d}/{d.year}"


def render(spec: ReceiptSpec) -> Image.Image:
    return _thermal(spec) if spec.layout == "thermal" else _a4(spec)


class _Canvas:
    """A page that grows downwards line by line."""

    def __init__(self, width: int, margin: int) -> None:
        self.width, self.margin, self.y = width, margin, margin
        self.ops: list[tuple[str, int, int, ImageFont.FreeTypeFont]] = []

    def text(self, s: str, f: ImageFont.FreeTypeFont, align: str = "left", gap: int = 8) -> None:
        w = int(f.getlength(s))
        x = {"left": self.margin, "center": (self.width - w) // 2,
             "right": self.width - self.margin - w}[align]
        self.ops.append((s, x, self.y, f))
        self.y += int(f.size * 1.25) + gap

    def pair(self, left: str, right: str, f: ImageFont.FreeTypeFont, gap: int = 8) -> None:
        self.ops.append((left, self.margin, self.y, f))
        self.ops.append((right, self.width - self.margin - int(f.getlength(right)), self.y, f))
        self.y += int(f.size * 1.25) + gap

    def wrapped(self, s: str, f: ImageFont.FreeTypeFont, align: str = "left") -> None:
        line = ""
        for word in s.split():
            trial = f"{line} {word}".strip()
            if f.getlength(trial) > self.width - 2 * self.margin and line:
                self.text(line, f, align, gap=2)
                line = word
            else:
                line = trial
        if line:
            self.text(line, f, align)

    def rule(self, f: ImageFont.FreeTypeFont) -> None:
        dash = "-" * int((self.width - 2 * self.margin) / f.getlength("-"))
        self.text(dash, f, "center", gap=4)

    def image(self, min_height: int = 0) -> Image.Image:
        img = Image.new("RGB", (self.width, max(self.y + self.margin, min_height)), "white")
        draw = ImageDraw.Draw(img)
        for s, x, y, f in self.ops:
            draw.text((x, y), s, font=f, fill=INK)
        return img


def _thermal(spec: ReceiptSpec) -> Image.Image:
    c = _Canvas(width=576, margin=24)
    # DejaVu Sans Mono lacks some Vietnamese letters (ế, ả, ỉ); the proportional face has them all.
    regular, heavy = (("DejaVuSans.ttf", "DejaVuSans-Bold.ttf") if spec.locale == "vn"
                      else ("DejaVuSansMono.ttf", "DejaVuSansMono-Bold.ttf"))
    mono, bold = font(regular, 21), font(heavy, 26)
    cur = spec.currency
    c.text(spec.vendor, bold, "center")
    c.wrapped(spec.address, mono, "center")
    c.text(f"Receipt #{spec.number}", mono, "center")
    if spec.issued is not None:
        c.text(f"{format_date(spec)}  {spec.time}", mono, "center")
    c.rule(mono)
    for item in spec.items:
        label = item.description if item.quantity == 1 else f"{item.quantity} x {item.description}"
        c.pair(label, format_money(item.amount, cur, symbol=False), mono)
        if item.quantity != 1:
            c.text(f"   @ {format_money(item.unit_price, cur, symbol=False)}", mono, gap=4)
    c.rule(mono)
    tax_label = str(LOCALES[spec.locale]["tax_label"])
    c.pair("Subtotal", format_money(spec.subtotal, cur), mono)
    c.pair(f"{tax_label} {spec.tax_rate}%", format_money(spec.tax, cur), mono)
    c.pair("TOTAL", format_money(spec.total_printed, cur), bold)
    c.pair("Paid", spec.payment, mono)
    c.rule(mono)
    for line in spec.footer:
        c.wrapped(line, mono, "center")
    return c.image()


def _a4(spec: ReceiptSpec) -> Image.Image:
    c = _Canvas(width=1240, margin=90)
    sans, bold = font("DejaVuSans.ttf", 24), font("DejaVuSans-Bold.ttf", 24)
    title = font("DejaVuSans-Bold.ttf", 42)
    cur = spec.currency
    c.text(spec.vendor, title)
    c.wrapped(spec.address, sans)
    c.y += 30
    c.pair("SALES RECEIPT", f"No. {spec.number}", bold)
    if spec.issued is not None:
        c.pair("", f"Date: {format_date(spec)}", sans)
    c.y += 20
    # x of description, qty and unit price; the amount column is right-aligned at the last value
    cols = (c.margin, 700, 860, 1150)
    header_y = c.y
    c.ops += [("Description", cols[0], header_y, bold), ("Qty", cols[1], header_y, bold),
              ("Unit price", cols[2], header_y, bold)]
    c.ops.append(("Amount", cols[3] - int(bold.getlength("Amount")), header_y, bold))
    c.y += 44
    for item in spec.items:
        unit = format_money(item.unit_price, cur, symbol=False)
        amount = format_money(item.amount, cur, symbol=False)
        right = cols[3] - int(sans.getlength(amount))
        c.ops += [(item.description, cols[0], c.y, sans), (str(item.quantity), cols[1], c.y, sans),
                  (unit, cols[2], c.y, sans), (amount, right, c.y, sans)]
        c.y += 40
    c.y += 30
    tax_label = str(LOCALES[spec.locale]["tax_label"])
    c.text(f"Subtotal   {format_money(spec.subtotal, cur)}", sans, "right")
    c.text(f"{tax_label} {spec.tax_rate}%   {format_money(spec.tax, cur)}", sans, "right")
    c.text(f"Total   {format_money(spec.total_printed, cur)}", font("DejaVuSans-Bold.ttf", 30),
           "right")
    c.y += 20
    c.text(f"Payment: {spec.payment}", sans)
    c.y += 40
    for line in spec.footer:
        c.wrapped(line, sans)
    return c.image(min_height=1754)
