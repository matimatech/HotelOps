"""Fungsi parsing murni (tanpa I/O) untuk nilai yang di-scrape."""

from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit

_STOPWORDS = {"hotel", "resort", "spa", "the", "by", "at", "villa", "homestay", "guesthouse", "and"}

_REVIEW_COUNT_RE = re.compile(
    r"(\d+(?:[.,]\d{3})*)\s*(?:ulasan|reviews?|penilaian|komentar)\b",
    re.IGNORECASE,
)
_DECIMAL_SCORE_RE = re.compile(r"(?<!\d)(10(?:[.,]0)?|[0-9][.,]\d)(?!\d)")
_OUT_OF_TEN_SCORE_RE = re.compile(
    r"(?<!\d)(10|[0-9](?:[.,]\d)?)\s*(?:/|dari|out of)\s*10\b",
    re.IGNORECASE,
)
_EXPLICIT_STARS_RE = re.compile(
    r"(?<!\d)([1-5](?:[.,]5)?)\s*(?:bintang(?:\s+dari\s+5)?|stars?(?:\s+out\s+of\s+5)?|dari\s+5|out\s+of\s+5)\b",
    re.IGNORECASE,
)


def parse_price(text: str | None) -> int | None:
    """Parse harga Indonesia menjadi int IDR.

    Menangani "Rp392.015", "392,015", "Rp 1.250.000", "IDR 1.250.000,00".
    """
    if not text:
        return None
    cleaned = re.sub(r"[^0-9.,]", "", str(text))
    if not any(c.isdigit() for c in cleaned):
        return None

    if "." in cleaned and "," in cleaned:
        # titik ribuan, koma desimal
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        after_last = cleaned.rsplit(",", 1)[1]
        if len(after_last) == 3:
            cleaned = cleaned.replace(",", "")
        else:
            cleaned = cleaned.replace(",", ".")
    elif "." in cleaned:
        cleaned = cleaned.replace(".", "")

    try:
        value = int(float(cleaned))
    except (TypeError, ValueError):
        return None
    if value < 1000:
        return None
    return value


def parse_stars(text: str | None) -> float | None:
    """"4 dari 5" / "4" / "4,5" -> float dalam rentang 0.5..5.0."""
    if not text:
        return None
    match = re.search(r"\d+(?:[.,]\d+)?", str(text))
    if not match:
        return None
    try:
        value = float(match.group(0).replace(",", "."))
    except ValueError:
        return None
    if not (0.5 <= value <= 5.0):
        return None
    return value


def parse_stars_from_text(text: str | None) -> float | None:
    """Ekstrak rating bintang hanya dari frasa eksplisit ("4 bintang", "4,5 dari 5", "4-star")."""
    if not text:
        return None
    normalized = str(text).replace("-", " ")
    match = _EXPLICIT_STARS_RE.search(normalized)
    if not match:
        return None
    return parse_stars(match.group(1))


def parse_score(text: str | None) -> float | None:
    """"8,6" / "8.6 dari 10" -> float dalam rentang 0.0..10.0."""
    if not text:
        return None
    match = re.search(r"\d+(?:[.,]\d+)?", str(text))
    if not match:
        return None
    try:
        value = float(match.group(0).replace(",", "."))
    except ValueError:
        return None
    if not (0.0 <= value <= 10.0):
        return None
    return value


def parse_count(text: str | None) -> int | None:
    """"227 ulasan" / "1.234 ulasan" -> int; menolak angka desimal seperti "8,5"."""
    if not text:
        return None
    match = re.search(r"\d+(?:[.,]\d+)*", str(text))
    if not match:
        return None
    token = match.group(0)
    if "." in token and "," in token:
        return None
    if "." in token or "," in token:
        sep = "." if "." in token else ","
        parts = token.split(sep)
        # Hanya anggap pemisah ribuan bila semua grup setelah pertama persis 3 digit.
        if not all(len(part) == 3 for part in parts[1:]):
            return None
        token = "".join(parts)
    try:
        value = int(token)
    except ValueError:
        return None
    return value if value >= 0 else None


def parse_review_block(text: str | None) -> tuple[float | None, int | None]:
    """Ekstrak (guest_score, review_count) secara aman dari blok teks ulasan."""
    if not text:
        return None, None
    raw = str(text)

    review_count: int | None = None
    remainder = raw
    count_match = _REVIEW_COUNT_RE.search(raw)
    if count_match:
        review_count = parse_count(count_match.group(1))
        remainder = raw[: count_match.start()] + " " + raw[count_match.end() :]

    guest_score: float | None = None
    score_match = _OUT_OF_TEN_SCORE_RE.search(remainder) or _DECIMAL_SCORE_RE.search(remainder)
    if score_match:
        guest_score = parse_score(score_match.group(1))

    return guest_score, review_count


def clean_booking_url(url: str | None) -> str | None:
    """Buang query tracking/fragment dari URL halaman hotel agar kanonikal dan ringkas."""
    if not url:
        return None
    parts = urlsplit(url.strip())
    if not parts.scheme or not parts.netloc:
        return url.strip()
    if parts.path and parts.path != "/":
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    return url.strip()


def normalize_name(name: str) -> str:
    """Normalisasi nama hotel untuk pencocokan lintas platform."""
    if not name:
        return ""
    text = str(name).lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9 ]", " ", text)
    tokens = [t for t in text.split() if t and t not in _STOPWORDS]
    return " ".join(tokens)
