"""Scanned pages: the synthetic invoices of invoice-approval-workflow, rasterised like a scanner.

Source PDFs and their ground truth are copied from https://github.com/tantn89/invoice-approval-workflow
(MIT licence) into dataset/sources/invoice-approval-workflow/. Each page is rendered at a scanner
resolution, turned grey, tilted a fraction of a degree and given speckle, so there is no text layer
to lean on: the model has to read pixels, as with any scan.
"""

from __future__ import annotations

import io
import random
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pypdfium2 as pdfium
from PIL import Image

# Invoice traps that are about this project's checks; the others (approval thresholds, unknown
# vendors, due dates) are business rules of the invoice workflow, not of receipt reading.
ROUTE_FOR_TRAP = {(): ("posted", []), ("total_mismatch",): ("needs_review", ["arithmetic"]),
                  ("line_sum_mismatch",): ("needs_review", ["arithmetic"]),
                  ("scanned",): ("posted", [])}


def scan(pdf_path: Path, rng: random.Random) -> tuple[Image.Image, dict[str, Any]]:
    dpi = rng.choice((150, 200))
    pdf = pdfium.PdfDocument(str(pdf_path))
    try:
        page = pdf[0].render(scale=dpi / 72).to_pil().convert("L")
    finally:
        pdf.close()
    img = np.asarray(page, dtype=np.uint8)
    angle = rng.uniform(-0.8, 0.8)
    h, w = img.shape
    rot = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    img = cv2.warpAffine(img, rot, (w, h), borderValue=255)
    noise_rng = np.random.default_rng(rng.randrange(2**32))
    speckle = noise_rng.random(img.shape) < 0.002
    img = np.where(speckle, 0, img).astype(np.uint8)
    img = np.clip(img.astype(np.float32) * 0.92 + 12 + noise_rng.normal(0, 3, img.shape), 0, 255)
    out = Image.fromarray(img.astype(np.uint8))
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=80)
    buf.seek(0)
    return Image.open(buf).convert("L"), {"dpi": dpi, "rotation_deg": round(angle, 2),
                                          "jpeg_quality": 80}


def invoice_fields(record: dict[str, Any]) -> dict[str, Any]:
    """Map the invoice repo's ground truth onto this project's field names."""
    ex = record["extraction"]
    return {
        "document_type": "invoice",
        "vendor": ex["vendor_name"],
        "date": ex["invoice_date"],
        "currency": ex["currency"],
        "line_items": [{"description": li["description"], "quantity": li["quantity"],
                        "unit_price": li["unit_price"], "amount": li["amount"]}
                       for li in ex["line_items"]],
        "subtotal": ex["subtotal"],
        "tax": ex["tax"],
        "total": ex["total"],
        "payment_method": None,
    }
