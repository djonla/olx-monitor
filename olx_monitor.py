import os
import re
import time
import urllib.parse
import requests
from playwright.sync_api import sync_playwright

ARTIKLI = {
    "Attack Shark X68": {"cijena": 129.99, "moj_id": "81760224"},    # Upiši svoju cijenu u KM i ID svog oglasa iz linka
    "Attack Shark X11": {"cijena": 67.50, "moj_id": "82150755"},     # Upiši svoju cijenu u KM i ID svog oglasa iz linka
    "Logitech G502 Hero": {"cijena": 74.99, "moj_id": "82100310"},   # Upiši svoju cijenu u KM i ID svog oglasa iz linka
}

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "OVDJE_UPIŠI_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "OVDJE_UPIŠI_CHAT_ID")

INTERVAL_SEKUNDI = 3600


def posalji_telegram(poruka: str):
    if "OVDJE_UPIŠI" in TELEGRAM_TOKEN:
        print(f"[TEST OBAVIJEST]\n{poruka}\n")
        return

    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    try:
        requests.post(
            url,
            json={
                "chat_id": TELEGRAM_CHAT_ID,
                "text": poruka,
                "disable_web_page_preview": True,
            },
            timeout=10,
        )
    except Exception as e:
        print(f"Greška pri slanju na Telegram: {e}")


def parsiraj_cijenu(tekst: str):
    if not tekst or "dogovoru" in tekst.lower():
        return None
    match = re.search(r"([\d\.]+(?:,\d{1,2})?)\s*KM", tekst, re.IGNORECASE)
    if not match:
        return None
    broj_str = match.group(1).replace(".", "").replace(",", ".")
    try:
        return float(broj_str)
    except ValueError:
        return None


def formatiraj_cijenu(cijena: float) -> str:
    return f"{int(cijena)}" if cijena.is_integer() else f"{cijena:.2f}"


def formatiraj_broj_artikala(broj: int) -> str:
    if broj % 10 == 1 and broj % 100 != 11:
        return f"{broj} artikal je ispod tvoje cijene"
    elif 2 <= broj % 10 <= 4 and not (12 <= broj % 100 <= 14):
        return f"{broj} artikla su ispod tvoje cijene"
    else:
        return f"{broj} artikala je ispod tvoje cijene"


def provjeri_artikal(page, naziv: str, podaci: dict, svi_moji_id: list) -> str:
    tvoja_cijena = float(podaci["cijena"])
    moj_id = podaci["moj_id"]
    moj_oglas_link = f"https://olx.ba/artikal/{moj_id}"

    query = urllib.parse.quote(naziv)
    url = f"https://olx.ba/pretraga?q={query}&sort_by=price&sort_order=asc"

    print(f"Provjeravam: {naziv} (tvoja cijena: {formatiraj_cijenu(tvoja_cijena)} KM, samo NOVO)...")
    page.goto(url, wait_until="domcontentloaded", timeout=30000)

    try:
        page.wait_for_selector(".listing-card, a[href*='/artikal/']", timeout=15000)
    except Exception:
        pass
    page.wait_for_timeout(3000)

    kartice = page.locator(".listing-card").all()
    if not kartice:
        kartice = page.locator("a[href*='/artikal/']").all()

    najniza_konkurent = None
    najnizi_link = None
    pronadjeno_novo = 0
    ispod_moje_cijene = 0
    vidjeni_linkovi = set()

    for kartica in kartice[:40]:
        try:
            href = kartica.get_attribute("href")
            if not href:
                link_el = kartica.locator("a[href*='/artikal/']").first
                if link_el.count() > 0:
                    href = link_el.get_attribute("href")
            if not href:
                continue

            puni_link = href if href.startswith("http") else f"https://olx.ba{href}"

            if puni_link in vidjeni_linkovi:
                continue
            vidjeni_linkovi.add(puni_link)

            if any(m_id in puni_link for m_id in svi_moji_id if m_id):
                continue

            stanje = kartica.locator(".listing-card__condition")
            if stanje.count() == 0 or "novo" not in stanje.first.inner_text().strip().lower():
                continue

            tekst = kartica.inner_text()
            cijena = parsiraj_cijenu(tekst)

            if cijena is None or cijena <= 0:
                continue

            if (tvoja_cijena - cijena) >= 30:
                continue

            pronadjeno_novo += 1

            if cijena < tvoja_cijena:
                ispod_moje_cijene += 1

            if najniza_konkurent is None or cijena < najniza_konkurent:
                najniza_konkurent = cijena
                najnizi_link = puni_link
        except Exception:
            continue

    print(f"  -> Učitano kartica: {len(kartice)} | NOVO konkurenata: {pronadjeno_novo} | Ispod tvoje cijene: {ispod_moje_cijene}")

    if najniza_konkurent is None:
        return (
            f"⚪ {naziv}\n"
            f"Tvoja cijena: {formatiraj_cijenu(tvoja_cijena)} KM\n"
            f"Najniža cijena konkurencije: Nema drugih NOVO oglasa."
        )

    if najniza_konkurent < tvoja_cijena:
        return (
            f"🔻 {naziv} — CIJENA JE PALA!\n"
            f"📉 {formatiraj_broj_artikala(ispod_moje_cijene)}\n"
            f"Tvoja cijena: {formatiraj_cijenu(tvoja_cijena)} KM\n"
            f"Najniža cijena konkurencije: {formatiraj_cijenu(najniza_konkurent)} KM\n"
            f"🔗 Konkurent: {najnizi_link}\n"
            f"✏️ Uredi svoj oglas: {moj_oglas_link}"
        )
    else:
        return (
            f"✅ {naziv} — Tvoj artikal je najniži!\n"
            f"Tvoja cijena: {formatiraj_cijenu(tvoja_cijena)} KM\n"
            f"Najniža cijena konkurencije: {formatiraj_cijenu(najniza_konkurent)} KM"
        )


def pokreni_provjeru():
    izvjestaj = ["📊 OLX SATNI IZVJEŠTAJ (NOVO)\n"]
    svi_moji_id = [podaci["moj_id"] for podaci in ARTIKLI.values()]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        )
        page = context.new_page()

        for naziv, podaci in ARTIKLI.items():
            try:
                rezultat = provjeri_artikal(page, naziv, podaci, svi_moji_id)
                izvjestaj.append(rezultat)
            except Exception as e:
                izvjestaj.append(f"⚠️ {naziv} — Greška pri provjeri: {e}")

        browser.close()

    posalji_telegram("\n\n".join(izvjestaj))


if __name__ == "__main__":
    if os.getenv("GITHUB_ACTIONS") == "true":
        pokreni_provjeru()
    else:
        while True:
            pokreni_provjeru()
            print("Čekam 1 sat do sljedeće provjere...\n")
            time.sleep(INTERVAL_SEKUNDI)
