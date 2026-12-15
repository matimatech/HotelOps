import pytest

from hotelops.parse import (
    clean_booking_url,
    normalize_name,
    parse_count,
    parse_price,
    parse_review_block,
    parse_score,
    parse_stars,
    parse_stars_from_text,
)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Rp392.015", 392015),
        ("392,015", 392015),
        ("Rp 1.250.000", 1250000),
        ("IDR 1.250.000,00", 1250000),
        ("392015", 392015),
        ("N/A", None),
        ("", None),
        (None, None),
        ("Rp 0", None),
        ("Rp 1.250.000 /malam", 1250000),
        ("Habis", None),
    ],
)
def test_parse_price(text, expected):
    assert parse_price(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("4 dari 5", 4.0),
        ("4", 4.0),
        ("4,5", 4.5),
        ("0", None),
        ("30", None),
        ("450000", None),
        ("N/A", None),
        ("", None),
    ],
)
def test_parse_stars(text, expected):
    assert parse_stars(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("4 bintang dari 5", 4.0),
        ("4,5 bintang", 4.5),
        ("Hotel 3-star di Kuta", 3.0),
        ("The 1O1 Bali 30% OFF Rp 450.000", None),
        ("8,6 Sangat bagus · 227 ulasan", None),
        ("", None),
    ],
)
def test_parse_stars_from_text(text, expected):
    assert parse_stars_from_text(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("8,6", 8.6),
        ("8.6 dari 10", 8.6),
        ("227", None),
        (None, None),
    ],
)
def test_parse_score(text, expected):
    assert parse_score(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("227 ulasan", 227),
        ("1.234 ulasan", 1234),
        ("1,234 reviews", 1234),
        ("8,5", None),
        ("8.6", None),
        ("9,2", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_count(text, expected):
    assert parse_count(text) == expected


@pytest.mark.parametrize(
    "text,expected_score,expected_count",
    [
        ("8,4\nSangat bagus\n227 ulasan", 8.4, 227),
        ("Luar biasa\n9,2\n1.234 ulasan", 9.2, 1234),
        ("8.6 Excellent · 1,234 reviews", 8.6, 1234),
        ("8,1\nSangat baik", 8.1, None),
        ("81 ulasan", None, 81),
        ("10 dari 10\n15 ulasan", 10.0, 15),
        ("", None, None),
    ],
)
def test_parse_review_block(text, expected_score, expected_count):
    assert parse_review_block(text) == (expected_score, expected_count)


def test_clean_booking_url_strips_tracking_query():
    dirty = (
        "https://www.agoda.com/id-id/the-one-legian-hotel/hotel/bali-id.html"
        "?countryId=192&flightSearchCriteria=[object Object]&searchrequestid=abc"
    )
    assert clean_booking_url(dirty) == "https://www.agoda.com/id-id/the-one-legian-hotel/hotel/bali-id.html"
    assert clean_booking_url(None) is None


@pytest.mark.parametrize(
    "left,right",
    [
        ("Amed Sea Resort & Spa", "Amed Sea Resort and Spa Hotel"),
        ("The Amarta Villa", "Amarta"),
        ("Alila Villas Uluwatu", "ALILA VILLAS ULUWATU"),
    ],
)
def test_normalize_name_matches_variants(left, right):
    assert normalize_name(left) == normalize_name(right)


def test_normalize_name_keeps_location_tokens():
    assert normalize_name("Amed Sea Resort & Spa") == "amed sea"
    assert normalize_name("Amed Sea Resort and Spa Hotel") == "amed sea"
    assert "bali" in normalize_name("Amed Beach Bali")
    assert normalize_name("Kuta Homestay") == "kuta"
