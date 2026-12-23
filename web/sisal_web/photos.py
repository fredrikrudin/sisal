"""The picture on an ID card: check it, and store it as a fresh JPEG in one size.

The browser takes the picture with a camera, or opens a file, and sends the part that the person at the desk framed. It is
never stored as sent. Pillow decodes it (JPEG, PNG or WebP), turns it the right way up, cuts it to the shape of the photo
on the card (3 × 4), makes it at most 600 × 800 pixels and encodes a new JPEG. That drops everything else in the file,
such as the place and time a phone writes there.

It is an ordinary portrait for a person to compare. SISAL does no face recognition and stores no face template.
"""
from __future__ import annotations

import base64
import io

from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageStat, UnidentifiedImageError

MAX_BYTES = 2 * 1024 * 1024
MAX_SIDE = 4000
MIN_SIZE = (240, 320)       # smaller than this is a blur on the card
SIZE = (600, 800)           # the photo is about 25 mm wide on the card, so this is enough for a 600 dpi printer
FORMATS = {"PNG", "JPEG", "WEBP"}
KEEP_OLD_DAYS = 30          # a replaced or unused picture is deleted after this, unless a card still needs it


def _jpeg(im: Image.Image) -> bytes:
    """Encode as a new JPEG, without any metadata."""
    out = io.BytesIO()
    im.save(out, "JPEG", quality=88)
    return out.getvalue()


def make_photo(data: bytes) -> bytes:
    """Turn a picture from the desk into the stored JPEG. Raises ValueError, with a message for the user, if it cannot be
    used."""
    if len(data) > MAX_BYTES:
        raise ValueError("The picture must be at most 2 MB")
    try:
        with Image.open(io.BytesIO(data)) as src:
            if src.format not in FORMATS:
                raise ValueError("Use a JPEG, PNG or WebP picture")
            if max(src.size) > MAX_SIDE:
                raise ValueError(f"The picture must be at most {MAX_SIDE} pixels on each side")
            im = ImageOps.exif_transpose(src).convert("RGB")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError):
        raise ValueError("That file is not a picture SISAL can read") from None
    w = min(im.width, im.height * 3 // 4)
    if w < MIN_SIZE[0]:
        raise ValueError(f"The picture is too small. It must be at least {MIN_SIZE[0]} × {MIN_SIZE[1]} pixels")
    im = ImageOps.fit(im, SIZE if w > SIZE[0] else (w, w * 4 // 3), Image.Resampling.LANCZOS)
    if ImageStat.Stat(im.convert("L")).stddev[0] < 4:          # one flat colour: the lens is covered, or no signal
        raise ValueError("The picture is empty. Check that nothing covers the camera")
    return _jpeg(im)


def data_url(jpeg: bytes) -> str:
    """JPEG bytes as a data: URL, for the card and the pages."""
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()


def demo_photo(name: str, hue: int) -> bytes:
    """A drawn stand-in with the initials, for the sample people in demo mode."""
    im = Image.new("RGB", (300, 400), f"hsl({hue},25%,82%)")
    d, dark = ImageDraw.Draw(im), f"hsl({hue},20%,62%)"
    d.ellipse((76, 80, 224, 228), fill=dark)
    d.ellipse((24, 270, 276, 620), fill=dark)
    d.text((150, 154), "".join(w[0] for w in name.split()[:2]).upper(), fill="white", anchor="mm", font=ImageFont.load_default(60))
    return _jpeg(im)
