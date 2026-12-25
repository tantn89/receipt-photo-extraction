"""Make a clean document render look like a phone photo, at a chosen severity.

Severity 0 is a flat, well-lit shot; 3 is a quick, tilted photo in poor light that a person can
still read. "unreadable" is beyond that on purpose: blurred until the numbers are gone. Every
parameter drawn is returned, so the label records exactly what was done to each image.
"""

from __future__ import annotations

import io
import random
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray
from PIL import Image

Array = NDArray[np.uint8]

# Per severity: max rotation (deg), corner jitter (share of size), light falloff, blur sigma,
# noise sigma, JPEG quality, chance of a cast shadow.
_COLUMNS = ("rotate", "warp", "light", "blur", "noise", "jpeg", "shadow")
_TABLE: dict[int | str, tuple[float, ...]] = {
    0: (1.0, 0.00, 0.05, 0.0, 2, 92, 0),
    1: (4.0, 0.03, 0.15, 0.6, 4, 85, 0.3),
    2: (8.0, 0.06, 0.30, 1.1, 6, 75, 0.6),
    3: (12.0, 0.09, 0.45, 1.6, 9, 65, 1),
    "unreadable": (6.0, 0.05, 0.35, 9.0, 8, 55, 0.5),
}
LEVELS = {level: dict(zip(_COLUMNS, values, strict=True)) for level, values in _TABLE.items()}
LONG_SIDE = 1400  # what a phone photo is usually resized to before upload


def photograph(doc: Image.Image, severity: int | str, rng: random.Random
               ) -> tuple[Image.Image, dict[str, Any]]:
    """Return the "photo" and the effect parameters actually used."""
    level = LEVELS[severity]
    page = np.asarray(doc.convert("RGB"), dtype=np.uint8)
    h, w = page.shape[:2]
    pad = int(max(h, w) * 0.18)
    canvas = _background(h + 2 * pad, w + 2 * pad, rng)
    params: dict[str, Any] = {"severity": severity}

    # Perspective: move each page corner a little, then rotate the whole quad.
    jitter = level["warp"]
    src = np.array([[0, 0], [w, 0], [w, h], [0, h]], dtype=np.float32)
    shift = np.array([[rng.uniform(-jitter, jitter) * w, rng.uniform(-jitter, jitter) * h]
                      for _ in range(4)], dtype=np.float32)
    dst = src + shift + pad
    angle = rng.uniform(-level["rotate"], level["rotate"])
    centre = (canvas.shape[1] / 2, canvas.shape[0] / 2)
    rot = cv2.getRotationMatrix2D(centre, angle, 1.0)
    dst = cv2.transform(dst[None], rot)[0].astype(np.float32)
    matrix = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(page, matrix, (canvas.shape[1], canvas.shape[0]),
                                 borderValue=(0, 0, 0))
    mask = cv2.warpPerspective(np.full((h, w), 255, np.uint8), matrix,
                               (canvas.shape[1], canvas.shape[0]))
    photo = np.where(mask[..., None] > 0, warped, canvas)
    params |= {"rotation_deg": round(angle, 2), "warp": jitter}

    photo = _lighting(photo, level["light"], rng)
    if rng.random() < level["shadow"]:
        photo = _shadow(photo, rng)
        params["shadow"] = True
    if level["blur"] > 0:
        sigma = level["blur"] * rng.uniform(0.8, 1.2)
        photo = cv2.GaussianBlur(photo, (0, 0), sigma)
        params["blur_sigma"] = round(sigma, 2)
    noise = np.random.default_rng(rng.randrange(2**32)).normal(0, level["noise"], photo.shape)
    photo = np.clip(photo.astype(np.float32) + noise, 0, 255).astype(np.uint8)

    scale = LONG_SIDE / max(photo.shape[:2])
    photo = cv2.resize(photo, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    quality = int(level["jpeg"])
    params |= {"noise_sigma": level["noise"], "jpeg_quality": quality}
    return _jpeg_roundtrip(Image.fromarray(photo), quality), params


def _background(h: int, w: int, rng: random.Random) -> Array:
    """A plain desk: one colour, a soft gradient and grain."""
    base = np.array(rng.choice([(120, 92, 66), (168, 150, 128), (70, 72, 78), (190, 186, 178)]),
                    np.float32)
    ramp = np.linspace(rng.uniform(0.8, 1.0), rng.uniform(1.0, 1.15), w, dtype=np.float32)
    bg = base[None, None, :] * ramp[None, :, None] * np.ones((h, 1, 1), np.float32)
    grain = np.random.default_rng(rng.randrange(2**32)).normal(0, 6, (h, w, 1))
    return np.clip(bg + grain, 0, 255).astype(np.uint8)


def _lighting(photo: Array, strength: float, rng: random.Random) -> Array:
    """Light from one side: brightness falls off across the frame."""
    h, w = photo.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = rng.uniform(0, w), rng.uniform(0, h)
    dist = np.hypot(xx - cx, yy - cy) / np.hypot(w, h)
    gain = 1.0 - strength * dist
    lit: Array = np.clip(photo.astype(np.float32) * gain[..., None], 0, 255).astype(np.uint8)
    return lit


def _shadow(photo: Array, rng: random.Random) -> Array:
    """A soft dark band, like a hand or a phone between the lamp and the paper."""
    h, w = photo.shape[:2]
    shade = np.zeros((h, w), np.float32)
    x0 = int(rng.uniform(0.2, 0.8) * w)
    pts = np.array([[x0, 0], [x0 + int(0.25 * w), 0], [x0 + int(rng.uniform(-0.2, 0.2) * w), h],
                    [x0 - int(0.15 * w), h]], np.int32)
    cv2.fillPoly(shade, [pts], 1.0)
    soft = cv2.GaussianBlur(shade, (0, 0), w * 0.04)
    gain = 1.0 - rng.uniform(0.25, 0.4) * soft
    return np.clip(photo.astype(np.float32) * gain[..., None], 0, 255).astype(np.uint8)


def _jpeg_roundtrip(img: Image.Image, quality: int) -> Image.Image:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    buf.seek(0)
    return Image.open(buf).convert("RGB")
