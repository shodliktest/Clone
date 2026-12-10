#!/usr/bin/env python3
"""Streamlit Cloud ilovasini uyg'otadi.

Mantiq:
  • Sahifada «Kirish» tugmasi ko'rinsa — ilova uyg'oq. Qayta urinmasdan darhol chiqadi
    (keyingi tekshiruvni 30 daqiqadan keyingi cron o'zi qiladi).
  • «Yes, get this app back up!» tugmasi ko'rinsa — uni bosadi, sahifani qayta ochadi va
    «Kirish» tugmasi paydo bo'lguncha urinadi (jami 3 marta).
  • Ikkalasi ham ko'rinmasa — urinish muvaffaqiyatsiz, keyingisiga o'tadi.
Chiqish kodi: 0 — «Kirish» ko'rindi; 1 — ko'rinmadi.
Ishlatish: python scripts/wake_streamlit.py <APP_URL>
"""
import re
import sys
import time

from playwright.sync_api import sync_playwright

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
KIRISH_RE = re.compile(r"^\s*kirish\s*$", re.I)
WAKE_RE = re.compile(r"get this app back up", re.I)
ATTEMPTS = 3


def visible_button(page, name_re):
    loc = page.get_by_role("button", name=name_re)
    return loc.first if loc.count() and loc.first.is_visible() else None


def open_page(page, url):
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    time.sleep(10)                                   # Streamlit elementlari chizilishi uchun


def wake_once(page, url):
    """True — «Kirish» ko'rindi. False — bu urinishda ko'rinmadi."""
    open_page(page, url)
    if visible_button(page, KIRISH_RE):
        print("✅ «Kirish» tugmasi ko'rindi — ilova uyg'oq. Qayta urinilmaydi.", flush=True)
        return True

    wake = visible_button(page, WAKE_RE)
    if wake is None:
        print("⚠️ Na «Kirish», na «wake up» tugmasi ko'rinmadi.", flush=True)
        return False

    print("🔔 «Wake up» tugmasi bosilmoqda...", flush=True)
    wake.click()
    time.sleep(45)                                   # ilova ko'tarilishi uchun
    page.reload(wait_until="load", timeout=60000)
    time.sleep(5)
    if visible_button(page, KIRISH_RE):
        print("🎉 Uyg'otildi — «Kirish» tugmasi ko'rindi.", flush=True)
        return True
    print("⚠️ Bosildi, lekin «Kirish» hali ko'rinmadi.", flush=True)
    return False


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
                except Exception as e:               # noqa: BLE001
                    print(f"⚠️ Xato: {str(e)[:200]}", flush=True)
                if attempt < ATTEMPTS:
                    time.sleep(15)
            print("❌ 3 urinishdan keyin ham «Kirish» tugmasi ko'rinmadi.", flush=True)
            return 1
        finally:
            browser.close()


if __name__ == "__main__":
    sys.exit(main())
