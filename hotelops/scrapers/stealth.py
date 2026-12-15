"""Helper anti-deteksi — satu-satunya sumber helper stealth di proyek ini."""

import random
import time

from playwright.sync_api import BrowserContext


def apply_stealth_mode(context: BrowserContext):
    """Konfigurasi stealth yang konsisten dengan fingerprint Chromium aktual.

    Menghindari override User-Agent lawas atau `navigator.platform` yang bentrok
    dengan Sec-CH-UA / TLS fingerprint Chromium (penyebab umum blokir WAF).
    """
    context.add_init_script("""
        Object.defineProperty(navigator, 'webdriver', {
            get: () => undefined
        });
        Object.defineProperty(navigator, 'languages', {
            get: () => ['id-ID', 'id', 'en-US', 'en']
        });
    """)

    context.set_extra_http_headers({
        "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
    })


def random_delay(min_sec=2, max_sec=4):
    """Sleep for a random duration between min_sec and max_sec."""
    time.sleep(random.uniform(min_sec, max_sec))


def simulate_human_mouse(page):
    """Simulate random human-like mouse movements."""
    viewport = page.viewport_size or {"width": 1366, "height": 768}
    width, height = viewport["width"], viewport["height"]
    for _ in range(random.randint(3, 4)):
        x, y = random.randint(0, width), random.randint(0, height)
        page.mouse.move(x, y, steps=random.randint(5, 10))
        time.sleep(random.uniform(0.2, 0.8))
