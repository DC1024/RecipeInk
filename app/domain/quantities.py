"""Only parse a whole, bounded measurement. Never scan recipe prose for numbers."""
from fractions import Fraction
import re

VULGAR = dict(zip("¼½¾⅐⅑⅒⅓⅔⅕⅖⅗⅘⅙⅚⅛⅜⅝⅞", (
    "1/4", "1/2", "3/4", "1/7", "1/9", "1/10", "1/3", "2/3", "1/5", "2/5", "3/5",
    "4/5", "1/6", "5/6", "1/8", "3/8", "5/8", "7/8"), strict=True))
NUM = r"(?:[0-9]{1,12}\s+[0-9]{1,6}/[0-9]{1,6}|[0-9]{1,6}/[0-9]{1,6}|[0-9]{1,18}(?:\.[0-9]{1,16})?|\.[0-9]{1,16})"
MEASURE = re.compile(rf"(?P<low>-?{NUM})(?:\s*[-–—~～至]\s*(?P<high>{NUM}))?"
                     r"\s*(?P<unit>[a-zA-Z.°℃℉\u4e00-\u9fff ]{1,36})?")
DECIMAL = re.compile(r"[0-9]{1,128}(?:\.[0-9]{1,128})?")


def normalize(value):
    text = str(value).strip().replace("⁄", "/")
    if not text.isascii():
        text = "".join(" " + VULGAR[c] if c in VULGAR else c for c in text)
    text = re.sub(r"(?<=[0-9])\s*/\s*(?=[0-9])", "/", text)
    return re.sub(r"\s+", " ", text.strip())


def number(text):
    whole, _, part = text.rpartition(" ")
    try:
        n = Fraction(part)
        if whole:
            if n >= 1:
                return None
            n += int(whole)
        return n
    except (ValueError, ZeroDivisionError):
        return None


def amount_number(value):
    """Allow exact fractions for ingredients, independently of the decimal-only pour timeline."""
    text = str(value).strip()
    if DECIMAL.fullmatch(text):
        return Fraction(text)
    text = normalize(text)
    return number(text) if re.fullmatch(NUM, text) else None


def parse(value, unit):
    text = normalize(value)
    m = MEASURE.fullmatch(text)
    if not m or (unit and m["unit"]):
        return None
    raw = (unit or m["unit"] or "").strip()
    low = number(m["low"])
    high = number(m["high"]) if m["high"] else None
    if low is None or (m["high"] and (high is None or high < low)):
        return None
    if low < 0 and (high is not None or "/" in text):
        return None
    return ((low,) if high is None else (low, high)), raw


def decimal(n, places=6):
    """Round half up once at adoption. Never turn a nonzero amount into zero."""
    scale = 10 ** places
    q = int(abs(n) * scale + Fraction(1, 2))
    if n and not q:
        return None
    a, b = divmod(q, scale)
    return ("-" if n < 0 else "") + f"{a}.{b:0{places}d}".rstrip("0").rstrip(".")
