"""Open a file, fix its orientation, size it for the model, and measure whether it is readable.

A photo too blurred to read is sent to a person here, before any model call: it saves the cost of
a call that can only guess. The thresholds are set on the dev split (see QUALITY_* below).
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageOps, UnidentifiedImageError

MODEL_LONG_SIDE = 1600  # larger costs more tokens without reading small print better
# Calibrated on the dev split only, on 2026-12-25. Sharpness: the two unreadable dev photos score
# 28.6 and 38.9, the least sharp readable one 53.0 (a real CORD photo), severity-3 photos 159+.
# Contrast: a readable CORD photo has 13.5, so the contrast gate only catches near-blank frames.
QUALITY_MIN_SHARPNESS = 45.0
QUALITY_MIN_CONTRAST = 8.0
PDF_DPI = 150


class UnreadableFileError(Exception):
    """The file is not an image or PDF we can open: corrupt, truncated or another format."""


@dataclass(frozen=True)
class Quality:
    sharpness: float  # strength of the strongest edges (text strokes): low means blurred
    brightness: float
    contrast: float  # standard deviation of grey levels
    width: int
    height: int

    def problems(self) -> list[str]:
        out = []
        if self.sharpness < QUALITY_MIN_SHARPNESS:
            out.append(f"blurred (sharpness {self.sharpness:.0f} < {QUALITY_MIN_SHARPNESS:.0f})")
        if self.contrast < QUALITY_MIN_CONTRAST:
            out.append(f"low contrast ({self.contrast:.0f} < {QUALITY_MIN_CONTRAST:.0f})")
        return out


@dataclass(frozen=True)
class Prepared:
    image: Image.Image  # RGB, at most MODEL_LONG_SIDE on its long side
    quality: Quality
    pages: int


def load(path: Path) -> Prepared:
    data = path.read_bytes()
    pages = 1
    if data[:5] == b"%PDF-":
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as exc:
            raise UnreadableFileError(f"{path.name}: not a readable PDF") from exc
        try:
            pages = len(pdf)
            image = pdf[0].render(scale=PDF_DPI / 72).to_pil()
        finally:
            pdf.close()
    else:
        try:
            image = Image.open(io.BytesIO(data))
            image.load()  # a truncated file fails here, not later
        except (UnidentifiedImageError, OSError) as exc:
            raise UnreadableFileError(f"{path.name}: not a readable image") from exc
        image = ImageOps.exif_transpose(image)
    image = image.convert("RGB")
    image.thumbnail((MODEL_LONG_SIDE, MODEL_LONG_SIDE))
    return Prepared(image, measure(image), pages)


def measure(image: Image.Image) -> Quality:
    """Measured on the image the model would get.

    Sharpness is the 99.5th percentile of the edge gradient after a median filter: the median
    removes sensor noise (which fools a plain Laplacian variance into calling a blurred, noisy photo
    sharp), and the top percentile looks at text strokes rather than at blank paper.
    """
    grey = np.asarray(image.convert("L"), dtype=np.uint8)
    smooth = cv2.medianBlur(grey, 5)
    gradient = np.hypot(cv2.Sobel(smooth, cv2.CV_64F, 1, 0), cv2.Sobel(smooth, cv2.CV_64F, 0, 1))
    return Quality(
        sharpness=float(np.percentile(gradient, 99.5)),
        brightness=float(grey.mean()),
        contrast=float(grey.std()),
        width=image.width,
        height=image.height,
    )


def second_look(image: Image.Image) -> Image.Image:
    """The image for the second pass: grey, local contrast boosted, a little smaller.

    A different view of the same page, so an answer that only holds for one rendering of the
    pixels shows up as a disagreement.
    """
    grey = np.asarray(image.convert("L"), dtype=np.uint8)
    boosted = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(grey)
    out = Image.fromarray(boosted).convert("RGB")
    out.thumbnail((int(MODEL_LONG_SIDE * 0.8), int(MODEL_LONG_SIDE * 0.8)))
    return out


def jpeg_bytes(image: Image.Image, quality: int = 85) -> bytes:
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=quality)
    return buf.getvalue()
