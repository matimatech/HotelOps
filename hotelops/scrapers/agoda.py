"""Scraper Agoda — dikonversi dari `scrapers/agoda_scraper.py` ke kontrak hotelops."""

from __future__ import annotations

import random
import re
from playwright.sync_api import Page

from ..dates import fmt_iso
from ..parse import (
    clean_booking_url,
    parse_count,
    parse_price,
    parse_review_block,
    parse_score,
    parse_stars_from_text,
)
from .base import (
    SearchQuery,
    SelectorError,
    browser_page,
    debug_dump,
    empty_row,
)
from .stealth import random_delay, simulate_human_mouse

PLATFORM = "agoda"
BASE_URL = "https://www.agoda.com/id-id/"

SEL_CARD = "li[data-selenium='hotel-item']"
SEL_CARD_CONTENT = "[data-element-name='property-card-content']"
SEL_NAME = (
    "h3[data-selenium='hotel-name']",
    "[data-selenium='hotel-name']",
    "a[data-selenium='hotel-name']",
    "[data-element-name='property-card-content'] h3",
    "[class*='ScreenReaderOnly']",
)
SEL_AREA = (
    "[data-selenium='area-city-text']",
    "button[data-selenium='area-city-text']",
    "[data-element-name='property-card-location']",
)
SEL_STARS = (
    "[data-selenium='mosaic-hotel-rating']",
    "[aria-label*='bintang']",
    "[aria-label*='star']",
    "span",
)
SEL_REVIEW_BLOCK = (
    "[data-element-name='property-card-review']",
    "[data-selenium='review-score']",
)
SEL_SCORE_DIRECT = (
    "[data-element-name='property-card-review'] [data-element-name='review-score']",
    "[data-element-name='review-score']",
    "[data-selenium='review-score']",
)
SEL_FINAL = (
    "div[data-element-name='final-price'] span[data-selenium='display-price']",
    "[data-element-name='final-price'] [data-selenium='display-price']",
    "span[data-selenium='display-price']",
)
SEL_LIST = (
    "span[data-selenium='strike-price']",
    "s[data-selenium='display-price']",
    "[data-element-name='crossed-out-price']",
    "[data-selenium='crossed-out-price']",
    "div[data-element-name='final-price'] s",
    "div[data-element-name='final-price'] del",
)
SEL_LINK = ("a[data-selenium='hotel-name']", "a[class='PropertyCard__Link']", "a[href*='/hotel/']")
SEL_IMAGE = ("img[data-element-name='ssrweb-mosaicphotos']", "img[src*='agoda']", "img[src]")
SEL_NEXT = "#paginationNext"
SEL_CONTAINER = "div.container-agoda"
SEL_EMPTY = (
    "//*[@id='contentContainer']//p[contains(text(), \"We couldn't find any results\")]"
)
SEL_SEARCH_INPUT = "#textInput"
SEL_CHECKIN_BOX = '[data-selenium="checkInBox"]'
SEL_POPUP = ".Popup"
SEL_POPUP_OCCUPANCY = ".Popup__content_Occupancy"
SEL_SUBMIT = "xpath=//*[@id='Tabs-Container']/button//span[contains(text(),'CARI')]"

_NAME_SUFFIX_RE = re.compile(r"\s*(?:buka di tab baru|opens? in (?:a )?new tab)\s*$", re.IGNORECASE)
_MAP_SUFFIX_RE = re.compile(r"\s*(?:lihat di peta|view on map)\s*$", re.IGNORECASE)


def _first_attr(item: Page, selectors: tuple[str, ...], attr: str) -> str | None:
    for sel in selectors:
        el = item.query_selector(sel)
        if el:
            value = el.get_attribute(attr)
            if value:
                return value
    return None


def _text(item: Page, selector: str) -> str | None:
    el = item.query_selector(selector)
    if not el:
        return None
    for getter in (el.inner_text, el.text_content):
        try:
            text = (getter() or "").strip()
        except Exception:
            continue
        if text:
            return text
    return None


def _absolutize_agoda(url: str | None) -> str | None:
    if not url:
        return None
    if url.startswith("http://") or url.startswith("https://"):
        return url
    if url.startswith("//"):
        return f"https:{url}"
    return f"https://www.agoda.com{url}"


def _absolutize_image(url: str | None) -> str | None:
    if not url:
        return None
    if url.startswith("//"):
        return f"https:{url}"
    return url


def _first_attr_text(item: Page, selectors: tuple[str, ...]) -> str | None:
    for sel in selectors:
        text = _text(item, sel)
        if text:
            return text
    return None


def split_agoda_address(address: str | None) -> tuple[str | None, str | None]:
    """Pisahkan teks lokasi Agoda ("Legian, Bali - Lihat di peta") -> (subdistrict, regency)."""
    if not address:
        return None, None
    primary = re.split(r"\s+[-–·|]\s+", address.strip(), maxsplit=1)[0]
    primary = _MAP_SUFFIX_RE.sub("", primary).strip(" ,-")
    if not primary:
        return None, None
    parts = [p.strip() for p in primary.split(",") if p.strip()]
    if len(parts) >= 2:
        return parts[0], parts[1]
    return parts[0], None


def _extract_stars(item: Page) -> float | None:
    for sel in SEL_STARS:
        for element in item.query_selector_all(sel):
            candidates = []
            try:
                aria = element.get_attribute("aria-label")
                if aria:
                    candidates.append(aria)
            except Exception:
                pass
            try:
                text = element.text_content()
                if text:
                    candidates.append(text)
            except Exception:
                pass
            for candidate in candidates:
                stars = parse_stars_from_text(candidate)
                if stars is not None:
                    return stars
    return None


def extract_card(item: Page, q: SearchQuery) -> dict | None:
    """Ekstrak satu kartu Agoda. Return None bila field minimum tidak ada."""
    card_content = item.query_selector(SEL_CARD_CONTENT)
    if not card_content:
        return None

    row = empty_row(PLATFORM, q)

    raw_name = _first_attr_text(item, SEL_NAME)
    if not raw_name:
        return None
    hotel_name = _NAME_SUFFIX_RE.sub("", raw_name).strip()
    if not hotel_name:
        return None
    row["hotel_name"] = hotel_name

    hotel_id = card_content.get_attribute("property-id") or item.get_attribute("data-hotelid")
    if not hotel_id:
        return None
    row["platform_hotel_id"] = str(hotel_id).strip()

    # Lokasi dari atribut semantik langsung (tanpa class hash styled-components).
    address = _first_attr_text(item, SEL_AREA)
    subdistrict, regency = split_agoda_address(address)
    row["subdistrict"] = subdistrict
    row["regency"] = regency

    row["hotel_stars"] = _extract_stars(item)

    review_text = _first_attr_text(item, SEL_REVIEW_BLOCK)
    guest_score, review_count = parse_review_block(review_text)
    if guest_score is None:
        guest_score = parse_score(_first_attr_text(item, SEL_SCORE_DIRECT))
    if review_count is None and review_text:
        for line in review_text.splitlines():
            if any(kw in line.lower() for kw in ("ulasan", "review", "penilaian")):
                review_count = parse_count(line)
                if review_count is not None:
                    break
    row["guest_score"] = guest_score
    row["review_count"] = review_count

    final_price = parse_price(_first_attr_text(item, SEL_FINAL))
    row["final_price"] = final_price
    row["list_price"] = parse_price(_first_attr_text(item, SEL_LIST))

    row["booking_url"] = clean_booking_url(_absolutize_agoda(_first_attr(item, SEL_LINK, "href")))
    row["image_url"] = _absolutize_image(_first_attr(item, SEL_IMAGE, "src"))

    if not row["final_price"] or not row["platform_hotel_id"] or not row["hotel_name"]:
        return None
    return row


def scroll_and_collect(page: Page, q: SearchQuery) -> list[dict]:
    """Scroll bertahap lalu ekstrak semua kartu pada halaman hasil saat ini."""
    try:
        page.wait_for_selector(SEL_CONTAINER, timeout=15000)
    except Exception:
        debug_dump(page, PLATFORM, "results-timeout")
        raise SelectorError(f"container hasil Agoda tidak muncul ({SEL_CONTAINER})")

    last_height = page.evaluate("document.body.scrollHeight")
    position = 0
    while position < last_height:
        remaining = last_height - position
        step = max(int(remaining * random.uniform(0.15, 0.20)), 200)
        page.evaluate(f"window.scrollBy(0, {step})")
        position += step
        random_delay(0.3, 0.8)
        new_height = page.evaluate("document.body.scrollHeight")
        if new_height > last_height:
            last_height = new_height

    rows: list[dict] = []
    items = page.query_selector_all(SEL_CARD)
    for item in items:
        try:
            item.scroll_into_view_if_needed()
            page.wait_for_timeout(300)
        except Exception:
            continue
        try:
            row = extract_card(item, q)
        except Exception as exc:
            print(f"[agoda] extract gagal: {exc}")
            continue
        if row:
            rows.append(row)
    return rows


def _select_dates(page: Page, q: SearchQuery) -> None:
    page.locator(SEL_CHECKIN_BOX).click()
    page.wait_for_timeout(800)
    page.locator(f'[data-selenium-date="{fmt_iso(q.check_in)}"]').click()
    page.wait_for_timeout(600)
    page.locator(f'[data-selenium-date="{fmt_iso(q.check_out)}"]').click()
    page.wait_for_timeout(600)


def _dismiss_blocking_popups(page: Page) -> None:
    """Tutup overlay/popup yang menghalangi interaksi (Agoda sering menampilkan promo)."""
    for _ in range(3):
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        # sembunyikan overlay cusco/promo iframe yang mengintersep pointer events
        try:
            page.evaluate(
                """() => {
                  for (const sel of ['#cusco-popup-container', '[data-element-name="cusco-popup-container"]', '.ab-message-layout', '[role="dialog"] iframe']) {
                    for (const el of document.querySelectorAll(sel)) { el.remove(); }
                  }
                  // iframe promo tanpa id
                  for (const f of document.querySelectorAll('iframe[data-testid="popup"], iframe[title="Popup Content"]')) {
                    const c = f.closest('div') || f; c.remove();
                  }
                }"""
            )
        except Exception:
            pass
        for selector in (SEL_POPUP, SEL_POPUP_OCCUPANCY, "#cusco-popup-container"):
            try:
                page.eval_on_selector(selector, "el => { el.style.display='none'; el.style.pointerEvents='none'; }")
            except Exception:
                pass
        page.wait_for_timeout(300)


def scrape(
    q: SearchQuery,
    *,
    headless: bool,
    max_pages: int | None = None,
    on_rows=None,
) -> list[dict]:
    """Scrape hasil pencarian Agoda untuk satu SearchQuery."""
    rows: list[dict] = []
    with browser_page(headless) as page:
        page.goto(BASE_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(2500)

        page.locator(SEL_SEARCH_INPUT).fill(q.city)
        page.wait_for_timeout(1200)
        _dismiss_blocking_popups(page)
        _select_dates(page, q)
        _dismiss_blocking_popups(page)
        simulate_human_mouse(page)

        try:
            with page.context.expect_page(timeout=15000) as new_page_info:
                page.click(SEL_SUBMIT)
            results = new_page_info.value
            results.wait_for_load_state("domcontentloaded")
        except Exception:
            # Agoda kadang membuka hasil di tab yang sama.
            page.click(SEL_SUBMIT)
            try:
                page.wait_for_load_state("domcontentloaded", timeout=30000)
            except Exception:
                pass
            results = page

        page_num = 1
        while True:
            page_rows = scroll_and_collect(results, q)
            rows.extend(page_rows)
            if on_rows is not None:
                on_rows(page_rows)
            print(f"[agoda] halaman {page_num}: {len(page_rows)} baris (total {len(rows)})")

            if max_pages is not None and page_num >= max_pages:
                break
            if not results.is_visible(SEL_NEXT, timeout=5000):
                break
            simulate_human_mouse(results)
            results.click(SEL_NEXT)
            random_delay(3, 5)
            results.wait_for_load_state("domcontentloaded")
            page_num += 1

    return rows

