from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from hotelops.cli import CsvSink, main
from hotelops.scrapers.agoda import extract_card, split_agoda_address
from hotelops.scrapers.base import SearchQuery, run_scraper, validate_row


class _FakeElement:
    def __init__(self, text: str = "", attrs: dict[str, str] | None = None):
        self._text = text
        self._attrs = attrs or {}

    def inner_text(self) -> str:
        return self._text

    def text_content(self) -> str:
        return self._text

    def get_attribute(self, name: str) -> str | None:
        return self._attrs.get(name)


class _FakeCard:
    def __init__(self, mapping: dict[str, _FakeElement | list[_FakeElement]], attrs: dict[str, str] | None = None):
        self._mapping = mapping
        self._attrs = attrs or {}

    def query_selector(self, selector: str):
        val = self._mapping.get(selector)
        if isinstance(val, list):
            return val[0] if val else None
        return val

    def query_selector_all(self, selector: str):
        val = self._mapping.get(selector)
        if val is None:
            return []
        return val if isinstance(val, list) else [val]

    def get_attribute(self, name: str) -> str | None:
        return self._attrs.get(name)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Legian, Bali - Lihat di peta", ("Legian", "Bali")),
        ("Seminyak, Bali - 1,2 km dari pusat", ("Seminyak", "Bali")),
        ("Kuta, Bali · Lihat di peta", ("Kuta", "Bali")),
        ("Ubud", ("Ubud", None)),
        ("", (None, None)),
        (None, (None, None)),
    ],
)
def test_split_agoda_address(raw, expected):
    assert split_agoda_address(raw) == expected


def test_agoda_extract_card_semantic_selectors():
    q = SearchQuery(city="Bali", check_in=date(2026, 12, 22), check_out=date(2026, 12, 23))
    card = _FakeCard(
        {
            "[data-element-name='property-card-content']": _FakeElement(attrs={"property-id": "248405"}),
            "h3[data-selenium='hotel-name']": _FakeElement("The ONE Legian Hotel buka di tab baru"),
            "[data-selenium='area-city-text']": _FakeElement("Legian, Bali - Lihat di peta"),
            "span": [_FakeElement("4 bintang dari 5")],
            "[data-element-name='property-card-review']": _FakeElement("8,1\nSangat bagus\n1.245 ulasan"),
            "div[data-element-name='final-price'] span[data-selenium='display-price']": _FakeElement("Rp 433.554"),
            "span[data-selenium='strike-price']": _FakeElement("Rp 650.000"),
            "a[data-selenium='hotel-name']": _FakeElement(
                attrs={"href": "/id-id/the-one-legian-hotel/hotel/bali-id.html?searchrequestid=xyz"}
            ),
            "img[data-element-name='ssrweb-mosaicphotos']": _FakeElement(
                attrs={"src": "//pix8.agoda.net/hotelImages/248405/0/sample.jpg"}
            ),
        }
    )

    row = extract_card(card, q)
    assert row is not None
    assert row["hotel_name"] == "The ONE Legian Hotel"
    assert row["platform_hotel_id"] == "248405"
    assert row["subdistrict"] == "Legian"
    assert row["regency"] == "Bali"
    assert row["hotel_stars"] == 4.0
    assert row["guest_score"] == 8.1
    assert row["review_count"] == 1245
    assert row["final_price"] == 433554
    assert row["list_price"] == 650000
    assert row["booking_url"] == "https://www.agoda.com/id-id/the-one-legian-hotel/hotel/bali-id.html"
    assert row["image_url"] == "https://pix8.agoda.net/hotelImages/248405/0/sample.jpg"


def test_validate_row_guards_ranges_and_dates():
    row = {
        "platform": "agoda",
        "platform_hotel_id": "123",
        "hotel_name": "Test Hotel",
        "final_price": 500000,
        "list_price": 400000,
        "hotel_stars": 9.0,
        "guest_score": 85.0,
        "review_count": -5,
        "city_search": "Bali",
        "check_in_date": date(2026, 12, 22),
        "check_out_date": date(2026, 12, 23),
    }
    cleaned = validate_row(row)
    assert cleaned["list_price"] is None
    assert cleaned["hotel_stars"] is None
    assert cleaned["guest_score"] is None
    assert cleaned["review_count"] is None

    bad_dates = dict(row, check_out_date=date(2026, 12, 22))
    with pytest.raises(ValueError, match="check_out_date"):
        validate_row(bad_dates)


def test_run_scraper_warns_when_optional_columns_all_empty(capsys):
    q = SearchQuery(city="Bali", check_in=date(2026, 12, 22), check_out=date(2026, 12, 23))

    def fake_scrape(query, *, headless, max_pages):
        return [
            {
                "platform": "agoda",
                "platform_hotel_id": "1",
                "hotel_name": "Hotel A",
                "final_price": 300000,
                "city_search": query.city,
                "check_in_date": query.check_in,
                "check_out_date": query.check_out,
            }
        ]

    rows = run_scraper("agoda", fake_scrape, q, headless=True, max_pages=1)
    assert len(rows) == 1
    out = capsys.readouterr().out
    assert "PERINGATAN: kolom 100% kosong" in out
    assert "guest_score" in out
    assert "subdistrict" in out


def test_csv_sink_removes_empty_tmp_on_abort_and_keeps_partial(tmp_path: Path):
    empty_target = tmp_path / "empty.csv"
    sink_empty = CsvSink(empty_target).open()
    assert sink_empty.tmp_path.exists()
    sink_empty.abort()
    assert not sink_empty.tmp_path.exists()

    partial_target = tmp_path / "partial.csv"
    sink_partial = CsvSink(partial_target).open()
    sink_partial.write_rows([{"platform": "agoda", "platform_hotel_id": "1", "hotel_name": "H", "final_price": 100000}])
    sink_partial.abort()
    assert sink_partial.tmp_path.exists()
    assert not partial_target.exists()


def test_cli_respects_env_headless_setting(monkeypatch, tmp_path: Path):
    captured: dict[str, bool] = {}

    def fake_scrape(q, *, headless, max_pages, on_rows=None):
        captured["headless"] = headless
        row = {
            "platform": "agoda",
            "platform_hotel_id": "1",
            "hotel_name": "Hotel A",
            "final_price": 350000,
            "guest_score": 8.5,
            "review_count": 100,
            "subdistrict": "Kuta",
            "city_search": q.city,
            "check_in_date": q.check_in,
            "check_out_date": q.check_out,
        }
        if on_rows:
            on_rows([row])
        return [row]

    monkeypatch.setenv("HOTELOPS_HEADLESS", "0")
    monkeypatch.setattr("hotelops.cli.get_scrape_fn", lambda platform: fake_scrape)

    rc = main(["scrape", "--platform", "agoda", "--city", "Bali", "--out-dir", str(tmp_path)])
    assert rc == 0
    assert captured["headless"] is False
