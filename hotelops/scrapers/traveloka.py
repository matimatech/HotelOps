"""Scraper Traveloka.

Alur navigasi/stealth diambil dari branch `feature/traveloka-scraper`; seluruh
blok ekstraksi Agoda di file lama dibuang dan diganti selector Traveloka.
Selector dapat berubah kapan saja — bila `scrape` menghasilkan 0 baris,
periksa `data/debug/traveloka-*.html`.
"""

from __future__ import annotations

import random
import time

from playwright.sync_api import Page

from ..dates import fmt_dmy_dash
from ..parse import (
    clean_booking_url,
    parse_count,
    parse_price,
    parse_review_block,
    parse_score,
    parse_stars,
    parse_stars_from_text,
)
from .base import (
    SearchQuery,
    SelectorError,
    browser_page,
    debug_dump,
    empty_row,
    validate_row,
)
from .stealth import random_delay, simulate_human_mouse

PLATFORM = "traveloka"
BASE_URL = "https://www.traveloka.com/id-id/"

SEL_PRODUCT_HOTEL = '[data-testid="product-pill-Hotel"]'
SEL_AUTOCOMPLETE = '[data-testid="autocomplete-field"]'
SEL_AUTOCOMPLETE_ITEM = '[data-testid="accom_autocomplete_item_0"]'
SEL_CHECKIN_FIELD = '[data-testid="check-in-date-field"]'
SEL_SUBMIT = '[data-testid="search-submit-button"]'
SEL_GUEST_POPUP = '//div[contains(text(),"Lihat sebagai tamu")]'

SEL_CARDS = ("[data-testid='hotel-card']", "[data-testid='srp-hotel-card']")
SEL_NEXT = ('[data-testid="pagination-next"]', 'button[aria-label="next"]')

SEL_NAME = ('[data-testid="hotel-name"]', "h3")
SEL_LOCATION = ('[data-testid="hotel-location"]', '[data-testid="hotel-area"]')
SEL_FINAL = ("[data-testid='final-price']",)
SEL_LIST = ('[data-testid="strike-price"]', "s", "del")
SEL_LINK = ('a[data-testid="hotel-card-link"]', 'a[href*="/hotel/"]')
SEL_IMAGE = ("img",)


def _text(item: Page, selectors: tuple[str, ...]) -> str | None:
    for sel in selectors:
        el = item.query_selector(sel)
        if not el:
            continue
        try:
            text = (el.inner_text() or "").strip()
        except Exception:
            continue
        if text:
            return text
    return None


def _attr(item: Page, selectors: tuple[str, ...], attr: str) -> str | None:
    for sel in selectors:
        el = item.query_selector(sel)
        if not el:
            continue
        value = el.get_attribute(attr)
        if value:
            return value
    return None


def _absolutize(url: str | None, base: str = "https://www.traveloka.com") -> str | None:
    if not url:
        return None
    if url.startswith("http://") or url.startswith("https://"):
        return url
    if url.startswith("//"):
        return f"https:{url}"
    return f"{base}{url}"


def _split_location(text: str | None) -> tuple[str | None, str | None]:
    if not text:
        return None, None
    parts = [p.strip() for p in text.replace("·", ",").split(",") if p.strip()]
    if len(parts) >= 2:
        return parts[0], parts[1]
    return parts[0] if parts else None, None


def extract_card(item: Page, q: SearchQuery) -> dict | None:
    row = empty_row(PLATFORM, q)

    name = _text(item, SEL_NAME)
    if not name:
        return None
    row["hotel_name"] = name

    href = _attr(item, SEL_LINK, "href")
    row["booking_url"] = clean_booking_url(_absolutize(href))
    if not row["booking_url"]:
        return None
    # platform_hotel_id: segmen terakhir path atau hash href.
    tail = row["booking_url"].rstrip("/").rsplit("/", 1)[-1]
    tail = tail.split("?")[0] or row["hotel_name"]
    row["platform_hotel_id"] = tail

    subdistrict, regency = _split_location(_text(item, SEL_LOCATION))
    row["subdistrict"] = subdistrict
    row["regency"] = regency

    row["final_price"] = parse_price(_text(item, SEL_FINAL))
    row["list_price"] = parse_price(_text(item, SEL_LIST))
    if not row["final_price"]:
        return None

    card_text = ""
    try:
        card_text = item.inner_text() or ""
    except Exception:
        pass

    row["hotel_stars"] = parse_stars(_text(item, ("[data-testid='star-rating']",))) or parse_stars_from_text(card_text)
    score = parse_score(_text(item, ("[data-testid='review-score']",)))
    count = parse_count(_text(item, ("[data-testid='review-count']",)))
    if score is None or count is None:
        fb_score, fb_count = parse_review_block(card_text)
        score = score if score is not None else fb_score
        count = count if count is not None else fb_count
    row["guest_score"] = score
    row["review_count"] = count
    row["image_url"] = _absolutize(_attr(item, SEL_IMAGE, "src"), base="")
    return row


def _card_selector(page: Page) -> str:
    for sel in SEL_CARDS:
        try:
            if page.query_selector(sel):
                return sel
        except Exception:
            continue
    raise SelectorError(f"kartu hotel Traveloka tidak ditemukan: {SEL_CARDS}")


def _scroll_to_bottom(page: Page) -> None:
    last_height = page.evaluate("document.body.scrollHeight")
    position = 0
    while position < last_height:
        remaining = last_height - position
        step = max(int(remaining * random.uniform(0.15, 0.20)), 200)
        page.evaluate(f"window.scrollBy(0, {step})")
        position += step
        random_delay(0.3, 0.9)
        new_height = page.evaluate("document.body.scrollHeight")
        if new_height > last_height:
            last_height = new_height


def _collect_page(page: Page, q: SearchQuery) -> list[dict]:
    _scroll_to_bottom(page)
    card_sel = _card_selector(page)
    rows: list[dict] = []
    for item in page.query_selector_all(card_sel):
        try:
            item.scroll_into_view_if_needed()
            page.wait_for_timeout(400)
        except Exception:
            continue
        try:
            row = extract_card(item, q)
        except Exception as exc:
            print(f"[traveloka] extract gagal: {exc}")
            continue
        if row:
            try:
                rows.append(validate_row(row))
            except (ValueError, TypeError) as exc:
                print(f"[traveloka] skip kartu: {exc}")
    return rows


def _search(page: Page, q: SearchQuery) -> None:
    page.goto(BASE_URL, wait_until="domcontentloaded")
    random_delay(2, 4)
    simulate_human_mouse(page)

    try:
        guest_btn = page.locator(SEL_GUEST_POPUP)
        guest_btn.wait_for(timeout=7000)
        guest_btn.click()
        random_delay(1, 2)
    except Exception:
        pass

    page.locator(SEL_PRODUCT_HOTEL).click()
    random_delay(0.8, 1.5)

    field = page.locator(SEL_AUTOCOMPLETE)
    field.click()
    random_delay(0.4, 0.9)
    for char in q.city:
        page.keyboard.type(char)
        time.sleep(random.uniform(0.07, 0.22))
    random_delay(0.8, 1.5)
    simulate_human_mouse(page)
    page.locator(SEL_AUTOCOMPLETE_ITEM).click()
    random_delay(0.8, 1.5)

    page.locator(SEL_CHECKIN_FIELD).click()
    random_delay(0.7, 1.2)
    page.locator(f'[data-testid="date-cell-{fmt_dmy_dash(q.check_in)}"]').click()
    random_delay(0.7, 1.2)
    page.locator(f'[data-testid="date-cell-{fmt_dmy_dash(q.check_out)}"]').click()
    random_delay(0.5, 1.0)

    simulate_human_mouse(page)
    page.click(SEL_SUBMIT)
    try:
        page.wait_for_load_state("networkidle", timeout=30000)
    except Exception:
        pass
    try:
        page.wait_for_selector(SEL_CARDS[0], timeout=20000)
    except Exception:
        try:
            page.wait_for_selector(SEL_CARDS[1], timeout=5000)
        except Exception:
            debug_dump(page, PLATFORM, "no-cards")
            raise SelectorError("hasil pencarian Traveloka tidak memuat kartu hotel")


def _click_next(page: Page) -> bool:
    for sel in SEL_NEXT:
        try:
            el = page.query_selector(sel)
        except Exception:
            continue
        if el:
            try:
                el.scroll_into_view_if_needed()
                el.click()
                random_delay(3, 5)
                return True
            except Exception:
                continue
    return False


def scrape(
    q: SearchQuery,
    *,
    headless: bool,
    max_pages: int | None = None,
    on_rows=None,
) -> list[dict]:
    rows: list[dict] = []
    with browser_page(headless) as page:
        _search(page, q)
        page_num = 1
        while True:
            page_rows = _collect_page(page, q)
            rows.extend(page_rows)
            if on_rows is not None:
                on_rows(page_rows)
            print(f"[traveloka] halaman {page_num}: {len(page_rows)} baris (total {len(rows)})")
            if max_pages is not None and page_num >= max_pages:
                break
            if not _click_next(page):
                break
            page_num += 1
    return rows
