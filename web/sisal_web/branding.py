"""Company logo: upload, scale and serve, for the web pages and for the card.

Uploads are never stored or served as sent. Pillow decodes the picture (PNG, JPEG or WebP only;
no SVG, which can carry scripts), checks its size, and encodes fresh PNGs. That strips metadata
and anything hidden in the file. Two versions are made from the same trimmed picture, so the
logo looks the same everywhere:

- web:  fits in 4 × 1 (for example 512 × 128 px), shown at most 32 px high on the pages.
- card: fits the band of the card, 120 × 20 design px, rendered 4× for a 300 dpi card printer,
        in its own colours or in white for the coloured band.

One scale (50 to 100 %) sets the size in both places, so the web preview matches the card.
"""
from __future__ import annotations

import base64
import hashlib
import io
from dataclasses import dataclass, field
from datetime import datetime, timezone

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 2 * 1024 * 1024
MAX_SIDE = 4000
FORMATS = {"PNG", "JPEG", "WEBP"}
WEB_BOX = (512, 128)        # pixels, 2× of the 32 px it is shown at
CARD_BOX = (480, 80)        # 4× the 120 × 20 design px slot in the card band
Image.MAX_IMAGE_PIXELS = MAX_SIDE * MAX_SIDE   # refuse decompression bombs


@dataclass
class Logo:
    """The finished versions of one uploaded logo, as PNG bytes. version changes with the picture and is used in the
    URL."""
    web: bytes
    card: bytes
    card_white: bytes
    width: int
    height: int
    version: str
    updated_by: str
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def _png(im: Image.Image) -> bytes:
    """Encode as a new PNG."""
    out = io.BytesIO()
    im.save(out, "PNG")            # no optimize: fast, and metadata is not copied
    return out.getvalue()


def _fit(im: Image.Image, box: tuple[int, int]) -> Image.Image:
    """A copy scaled down to fit the box. Never scaled up."""
    im = im.copy()
    im.thumbnail(box, Image.Resampling.LANCZOS)
    return im


def _trim(im: Image.Image) -> Image.Image:
    """Cut away empty margins, so the scale means the same for every logo."""
    alpha = im.getchannel("A")
    if alpha.getextrema()[0] == 255:                      # no transparency: trim near-white edges
        grey = ImageOps.invert(im.convert("L")).point(lambda v: 255 if v > 12 else 0)
        box = grey.getbbox()
    else:
        box = alpha.point(lambda v: 255 if v > 8 else 0).getbbox()
    return im.crop(box) if box else im


def make_logo(data: bytes, who: str) -> Logo:
    """Turn an uploaded file into a Logo. Raises ValueError, with a message for the user, if it is not a usable
    picture. who is saved as updated_by."""
    if len(data) > MAX_BYTES:
        raise ValueError("The logo must be at most 2 MB")
    try:
        with Image.open(io.BytesIO(data)) as src:
            if src.format not in FORMATS:
                raise ValueError("Upload a PNG, JPEG or WebP picture")
            if max(src.size) > MAX_SIDE or min(src.size) < 16:
                raise ValueError("The logo must be between 16 and 4000 pixels on each side")
            src.load()
            im = ImageOps.exif_transpose(src).convert("RGBA")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError):
        raise ValueError("That file is not a picture SISAL can read")
    im = _trim(im)
    card = _fit(im, CARD_BOX)
    white = Image.new("RGBA", card.size, (255, 255, 255, 0))      # one-colour version for the coloured band
    white.putalpha(card.getchannel("A") if card.getchannel("A").getextrema()[0] < 255
                   else ImageOps.invert(card.convert("L")))       # opaque logo: dark parts become white
    web = _fit(im, WEB_BOX)
    logo = Logo(_png(web), _png(card), _png(white), im.width, im.height, "", who)
    logo.version = hashlib.sha256(logo.web + logo.card).hexdigest()[:12]
    return logo


def data_url(png: bytes) -> str:
    """PNG bytes as a data: URL, for embedding in the card."""
    return "data:image/png;base64," + base64.b64encode(png).decode()
