"""Photos of things that are not receipts, which a client's inbox gets anyway.

A menu or a price flyer is full of prices and looks like a receipt to a careless reader; the
expected answer for all of these is "not a receipt", sent to a human.
"""

from __future__ import annotations

import random

from PIL import Image

from receipt_extraction.datagen.receipt_render import _Canvas, font

KINDS = ("menu", "flyer", "shopping_list", "business_card")


def render_other(kind: str, rng: random.Random) -> Image.Image:
    sans, bold = font("DejaVuSans.ttf", 26), font("DejaVuSans-Bold.ttf", 40)
    if kind == "menu":
        c = _Canvas(width=900, margin=70)
        c.text("Trattoria Bellavista", bold, "center")
        c.text("Lunch menu", sans, "center")
        c.y += 30
        for dish, price in rng.sample([("Margherita", "9.50"), ("Lasagne al forno", "12.00"),
                                       ("Risotto ai funghi", "13.50"), ("Tiramisu", "6.00"),
                                       ("Espresso", "2.20"), ("Insalata mista", "7.80")], 5):
            c.pair(dish, price, sans, gap=18)
        c.y += 20
        c.text("Service not included", sans, "center")
    elif kind == "flyer":
        c = _Canvas(width=900, margin=70)
        c.text("WEEKEND SALE", font("DejaVuSans-Bold.ttf", 64), "center")
        c.text("Up to 40% off garden tools", sans, "center")
        c.y += 30
        for item, price in [("Hose reel", "$24.99"), ("Pruning shears", "$12.49"),
                            ("Planter 30cm", "$8.99")]:
            c.pair(item, price, sans, gap=18)
        c.y += 20
        c.text("Sat-Sun only. While stocks last.", sans, "center")
    elif kind == "shopping_list":
        c = _Canvas(width=700, margin=60)
        c.text("To buy", bold)
        for item in rng.sample(["milk", "eggs", "bread", "apples", "coffee", "rice", "soap"], 5):
            c.text(f"- {item}", sans, gap=14)
    else:  # business card
        c = _Canvas(width=1000, margin=70)
        c.text("Alder & Finch Design", bold)
        c.text("Interior design studio", sans)
        c.y += 40
        c.text("hello@alderfinch.example", sans)
        c.text("www.alderfinch.example", sans)
    return c.image(min_height=560)
