#!/usr/bin/env python3
"""Streamlit Cloud ilovasini uyg'otadi (tez variant).

1) Sahifani ochadi, 10 soniya kutadi.
2) «Yes, get this app back up!» tugmasi bo'lsa — bosadi, 45 soniya kutadi, sahifani qayta ochadi.
3) Tugma hali ham ko'rinsa — urinish muvaffaqiyatsiz hisoblanadi.
Ishlatish: python scripts/wake_streamlit.py <APP_URL>
"""
import re
import sys
import time

from playwright.sync_api import sync_playwright

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
BUTTON_RE = re.compile(r"get this app back up", re.I)
ATTEMPTS = 3


def wake_button(page):
    loc = page.get_by_role("button", name=BUTTON_RE)
    return loc.first if loc.count() and loc.first.is_visible() else None


def wake_once(page, url):
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    time.sleep(10)                                   # Streamlit elementlari chizilishi uchun

    btn = wake_button(page)
    if btn is None:
        print(f"✅ Tugma yo'q — ilova ishlayapti. Sarlavha: {page.title()}", flush=True)
        return True

    print("🔔 Uyg'otish tugmasi topildi, bosilmoqda...", flush=True)
    btn.click()
    time.sleep(45)                                   # ilova ko'tarilishi uchun
    page.reload(wait_until="load", timeout=60000)
    time.sleep(5)

    if wake_button(page) is not None:
        raise RuntimeError("tugma bosildi, lekin ilova hali uyg'onmadi")
    print(f"🎉 Muvaffaqiyat. Sarlavha: {page.title()}", flush=True)
    return True


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    url = sys.argv[1]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            context = browser.new_context(user_agent=UA, locale="en-US")
            page = context.new_page()
            page.set_default_timeout(15000)
            for attempt in range(1, ATTEMPTS + 1):
                print(f"🚀 Urinish #{attempt}/{ATTEMPTS}: {url}", flush=True)
                try:
                    if wake_once(page, url):
                        return 0
                except Exception as e:               # noqa: BLE001 — har qanday xatoda qayta urinamiz
                    print(f"⚠️ Xato: {str(e)[:200]}", flush=True)
                    if attempt < ATTEMPTS:
                        time.sleep(15)
            print("❌ 3 marta urinishdan keyin ham uyg'otib bo'lmadi.", flush=True)
            return 1
        finally:
            browser.close()


if __name__ == "__main__":
    sys.exit(main())
