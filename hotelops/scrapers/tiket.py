"""Scraper Tiket.com.

Versi lama (`scrapers/tiket_scraper.py`) hanya salinan Agoda: seluruh selector
`property-card-content`/`final-price`/prefix `https://www.agoda.com` dibuang di
sini. Selector di bawah adalah selector Tiket dan dapat berubah kapan saja —
bila 0 baris, periksa `data/debug/tiket-*.html`.
"""

from __future__ import annotations

import random

from playwright.sync_api import Page

from ..dates import fmt_long_day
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

PLATFORM = "tiket"
BASE_URL = "https://www.tiket.com/id-id/hotel"
BASE_SITE = "https://www.tiket.com"

SEL_DESTINATION_INPUT = '[data-testid="destination-input"]'
SEL_DESTINATION_BOX = '[data-testid="destination-search-box"]'
SEL_HOTEL_LIST_ITEM = '[data-testid="hotel-list-item"]'
SEL_DATE_PICKER = '[data-testid="date-picker"]'
SEL_SEARCH_BUTTON = '[aria-label="search"]'
SEL_RESULTS_WRAPPER = '[data-testid="srp-main-wrapper"]'

SEL_CARDS = ("[data-testid='hotel-card']", "[data-testid='srp-hotel-card']")
SEL_NAME = ('[data-testid="hotel-name"]', "h3")
SEL_LOCATION = ('[data-testid="hotel-location"]', '[data-testid="hotel-area"]')
SEL_FINAL = ('[data-testid="hotel-price"]', '[data-testid="final-price"]')
SEL_LIST = ('[data-testid="strike-price"]', "del", "s")
SEL_LINK = ('a[href*="/hotel/"]',)
SEL_IMAGE = ("img[src]",)
SEL_NEXT = ('[data-testid="pagination-next"]', 'button[aria-label="next"]')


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


def _absolutize_tiket(url: str | None) -> str | None:
    if not url:
        return None
    if url.startswith("http://") or url.startswith("https://"):
        return url
    if url.startswith("//"):
        return f"https:{url}"
    return f"{BASE_SITE}{url}" if url.startswith("/") else f"{BASE_SITE}/{url}"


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

    booking_url = clean_booking_url(_absolutize_tiket(_attr(item, SEL_LINK, "href")))
    if not booking_url:
        return None
    row["booking_url"] = booking_url

    tail = booking_url.rstrip("/").rsplit("/", 1)[-1].split("?")[0]
    row["platform_hotel_id"] = tail or name

    subdistrict, regency = _split_location(_text(item, SEL_LOCATION))
    row["subdistrict"] = subdistrict
    row["regency"] = regency

    row["final_price"] = parse_price(_text(item, SEL_FINAL))
    if not row["final_price"]:
        return None
    row["list_price"] = parse_price(_text(item, SEL_LIST))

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

    image = _attr(item, SEL_IMAGE, "src")
    if image and image.startswith("//"):
        image = f"https:{image}"
    row["image_url"] = image
    return row


def _card_selector(page: Page) -> str:
    for sel in SEL_CARDS:
        if page.query_selector(sel):
            return sel
    raise SelectorError(f"kartu hotel Tiket tidak ditemukan: {SEL_CARDS}")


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
            print(f"[tiket] extract gagal: {exc}")
            continue
        if row:
            try:
                rows.append(validate_row(row))
            except (ValueError, TypeError) as exc:
                print(f"[tiket] skip kartu: {exc}")
    return rows


def _search(page: Page, q: SearchQuery) -> None:
    page.goto(BASE_URL, wait_until="domcontentloaded")
    random_delay(2, 4)
    simulate_human_mouse(page)

    page.locator(SEL_DESTINATION_INPUT).click()
    page.wait_for_timeout(800)
    page.locator(SEL_DESTINATION_BOX).fill(q.city)
    page.wait_for_timeout(1200)
    page.locator(SEL_HOTEL_LIST_ITEM).first.click()
    page.wait_for_timeout(800)

    page.locator(SEL_DATE_PICKER).click()
    page.wait_for_timeout(800)
    page.locator(f'[aria-label="{fmt_long_day(q.check_in)}"]').click()
    page.wait_for_timeout(600)
    page.locator(f'[aria-label="{fmt_long_day(q.check_out)}"]').click()
    page.wait_for_timeout(600)

    simulate_human_mouse(page)
    page.locator(SEL_SEARCH_BUTTON).click()
    try:
        page.wait_for_selector(SEL_RESULTS_WRAPPER, timeout=30000)
    except Exception:
        debug_dump(page, PLATFORM, "no-results-wrapper")
        raise SelectorError("halaman hasil Tiket tidak muncul (srp-main-wrapper)")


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
            print(f"[tiket] halaman {page_num}: {len(page_rows)} baris (total {len(rows)})")
            if max_pages is not None and page_num >= max_pages:
                break
            if not _click_next(page):
                break
            page_num += 1
    return rows
