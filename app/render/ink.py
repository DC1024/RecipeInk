"""Recipe illustration selection and bounded, offline one-bit rendering."""
from base64 import b64decode, b64encode
from functools import lru_cache
import io
import json
from pathlib import Path

from PIL import Image

from app.domain.recipe import InkPhoto

ROOT = Path(__file__).resolve().parents[1] / "web/ink"
CATALOG = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
FILES = {row["key"]: ROOT / row["file"] for row in CATALOG}


def artwork(doc):
    if doc.illustration is not None:
        return None if doc.illustration == "none" else doc.illustration
    names = (doc.name + " " + (doc.name_en or "")).lower()
    if "iced" in doc.tags and ("拿铁" in names or "latte" in names):
        return "latte"
    for row in CATALOG:
        if any(term in names for term in row["names"]):
            return row["key"]
    return next((row["key"] for row in CATALOG if doc.category and row.get("category") == doc.category), None)


@lru_cache(maxsize=len(FILES))
def builtin(key):
    with Image.open(FILES[key]) as image:
        return image.convert("L").resize((480, 480), Image.Resampling.LANCZOS)


def raster(choice, side):
    if isinstance(choice, InkPhoto):
        # Fixed dimensions, no arbitrary image decoders or metadata for user data.
        source = Image.frombytes("L", (256, 256), b64decode(choice.gray4), "raw", "L;4")
    else:
        source = builtin(choice)
    return source.resize((side, side), Image.Resampling.LANCZOS).convert(
        "1", dither=Image.Dither.FLOYDSTEINBERG)


def thumbnail(image):
    stream = io.BytesIO()
    image.save(stream, "PNG")
    return b64encode(stream.getvalue()).decode("ascii")
