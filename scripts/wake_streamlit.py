#!/usr/bin/env python3
"""Streamlit Cloud ilovasini uyg'otadi.

Ilova uxlab qolganda sahifada «Yes, get this app back up!» tugmasi chiqadi. Skript:
  1) sahifani ochadi va holatni aniqlaydi (uxlagan / ishlayotgan);
  2) uxlagan bo'lsa tugmani bosadi va ilova to'liq ishga tushguncha kutadi;
  3) natijani chiqaradi: 0 — ilova ishlayapti, 1 — uyg'otib bo'lmadi.

Ishlatish:  python scripts/wake_streamlit.py <APP_URL>
Muhit o'zgaruvchilari (ixtiyoriy):
  WAKE_ATTEMPTS   — urinishlar soni (standart 3)
  WAKE_BOOT_SEC   — tugma bosilgandan keyin kutish vaqti, soniyada (standart 240)
"""
import os
import re
import sys
import time
from datetime import datetime

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
WAKE_RE = re.compile(r"get this app back up", re.I)
RUNNING_SEL = '[data-testid="stAppViewContainer"]'
SCREENSHOT = "wake-failure.png"

ATTEMPTS = int(os.environ.get("WAKE_ATTEMPTS", "3"))
BOOT_SEC = int(os.environ.get("WAKE_BOOT_SEC", "240"))
PAGE_TIMEOUT_MS = 60_000


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def wake_button(page):
    """Ko'rinib turgan «uyg'otish» tugmasi yoki None."""
    loc = page.get_by_role("button", name=WAKE_RE)
    if loc.count() == 0:
        return None
    first = loc.first
    return first if first.is_visible() else None


def is_running(page) -> bool:
    return page.locator(RUNNING_SEL).count() > 0 and wake_button(page) is None


def wait_until(page, predicate, timeout_s: int, step_ms: int = 2000) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        page.wait_for_timeout(step_ms)
    return False


def wake_once(page, url: str) -> bool:
    page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)

    # Sahifa chizilishini kutamiz: yo tugma, yo ilova paydo bo'lsin
    settled = wait_until(page, lambda: wake_button(page) is not None or is_running(page), 60)
    if is_running(page):
        log("✅ Ilova allaqachon ishlayapti.")
        return True
    if not settled:
        raise RuntimeError("sahifa 60 soniyada javob bermadi (na tugma, na ilova)")

    # Uxlagan: tugmani bosamiz (bosilmasa 2 marta urinamiz)
    for click_no in range(1, 3):
        btn = wake_button(page)
        if btn is None:
            break
        log(f"🔔 Uyg'otish tugmasi topildi, bosilmoqda (#{click_no})...")
        btn.click()
        page.wait_for_timeout(8000)
        if wait_until(page, lambda: is_running(page) or wake_button(page) is None, 30):
            break

    log(f"⏳ Ilova ishga tushishini kutilmoqda (max {BOOT_SEC} soniya)...")
    if wait_until(page, lambda: is_running(page), BOOT_SEC, step_ms=3000):
        log("🎉 Ilova ishga tushdi.")
        return True
    raise RuntimeError("tugma bosildi, lekin ilova belgilangan vaqtda ishga tushmadi")


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    url = sys.argv[1]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            context = browser.new_context(user_agent=UA, locale="en-US")
            page = context.new_page()
            page.set_default_timeout(30_000)
            for attempt in range(1, ATTEMPTS + 1):
                log(f"🚀 Urinish #{attempt}/{ATTEMPTS}: {url}")
                try:
                    if wake_once(page, url):
                        return 0
                except (PlaywrightError, RuntimeError) as e:
                    log(f"⚠️ Urinish #{attempt} xato: {str(e)[:200]}")
                    try:
                        page.screenshot(path=SCREENSHOT, full_page=True)
                    except Exception:
                        pass
                    if attempt < ATTEMPTS:
                        time.sleep(15)
            log("❌ Barcha urinishlardan keyin ham ilovani uyg'otib bo'lmadi.")
            return 1
        finally:
            browser.close()


if __name__ == "__main__":
    sys.exit(main())
