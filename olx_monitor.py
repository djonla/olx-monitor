import json
import os
import re
import time
import urllib.parse
import requests
from playwright.sync_api import sync_playwright

ARTIKLI = {
    "Attack Shark X68": {"cijena": 69.99, "moj_id": "81760224"},
    "Attack Shark X11": {"cijena": 59.99, "moj_id": "82150755"},
    "Logitech G502 Hero": {"cijena": 69.99, "moj_id": "82100310"},
    "Logitech G Pro 2 Lightspeed": {"cijena": 189.99, "moj_id": "82229773"},
}

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "OVDJE_UPIŠI_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "OVDJE_UPIŠI_CHAT_ID")

INTERVAL_SEKUNDI = 3600
STATUS_INTERVAL_SEKUNDI = 5 * 3600 + 50 * 60  # ~6 sati (5h 50min zbog sitnih odstupanja crona)
STATE_FILE = "state.json"


def ucitaj_stanje() -> dict:
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"last_status_ts": 0, "jeftiniji": {}}


def sacuvaj_stanje(state: dict):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)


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


def provjeri_artikal(page, naziv: str, podaci: dict, svi_moji_id: list):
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
    jeftiniji_oglasi = {}  # {oglas_id: {"cijena": float, "link": str}}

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
                m_id = re.search(r"/artikal/(\d+)", puni_link)
                oglas_id = m_id.group(1) if m_id else puni_link
                jeftiniji_oglasi[oglas_id] = {"cijena": cijena, "link": puni_link}

            if najniza_konkurent is None or cijena < najniza_konkurent:
                najniza_konkurent = cijena
                najnizi_link = puni_link
        except Exception:
            continue

    print(f"  -> Učitano kartica: {len(kartice)} | NOVO konkurenata: {pronadjeno_novo} | Ispod tvoje cijene: {ispod_moje_cijene}")

    if najniza_konkurent is None:
        tekst_rez = (
            f"⚪ {naziv}\n"
            f"Tvoja cijena: {formatiraj_cijenu(tvoja_cijena)} KM\n"
            f"Najniža cijena konkurencije: Nema drugih NOVO oglasa."
        )
    elif najniza_konkurent < tvoja_cijena:
        tekst_rez = (
            f"🔻 {naziv} — CIJENA JE PALA!\n"
            f"📉 {formatiraj_broj_artikala(ispod_moje_cijene)}\n"
            f"Tvoja cijena: {formatiraj_cijenu(tvoja_cijena)} KM\n"
            f"Najniža cijena konkurencije: {formatiraj_cijenu(najniza_konkurent)} KM\n"
            f"🔗 Konkurent: {najnizi_link}\n"
            f"✏️ Uredi svoj oglas: {moj_oglas_link}"
        )
    else:
        tekst_rez = (
            f"✅ {naziv} — Tvoj artikal je najniži!\n"
            f"Tvoja cijena: {formatiraj_cijenu(tvoja_cijena)} KM\n"
            f"Najniža cijena konkurencije: {formatiraj_cijenu(najniza_konkurent)} KM"
        )

    return tekst_rez, jeftiniji_oglasi


def pokreni_provjeru():
    prvo_pokretanje = not os.path.exists(STATE_FILE)
    state = ucitaj_stanje()
    prosli_jeftiniji = state.get("jeftiniji", {})
    last_status_ts = state.get("last_status_ts", 0)
    now = time.time()

    izvjestaj = ["📊 OLX 6-SATNI IZVJEŠTAJ (NOVO)\n"]
    alarmi = []
    novo_stanje_jeftinijih = {}
    svi_moji_id = [podaci["moj_id"] for podaci in ARTIKLI.values()]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        )
        page = context.new_page()

        for naziv, podaci in ARTIKLI.items():
            moj_id = podaci["moj_id"]
            tvoja_cijena = float(podaci["cijena"])
            moj_oglas_link = f"https://olx.ba/artikal/{moj_id}"

            try:
                rezultat, trenutni_jeftiniji = provjeri_artikal(page, naziv, podaci, svi_moji_id)
                izvjestaj.append(rezultat)

                # Sačuvaj trenutne ID-eve i cijene za sljedeću provjeru
                novo_stanje_jeftinijih[moj_id] = {
                    oid: info["cijena"] for oid, info in trenutni_jeftiniji.items()
                }

                # Ako nije prvo pokretanje, provjeri ima li NOVI jeftiniji oglas ili dodatno sniženje
                if not prvo_pokretanje:
                    ranije = prosli_jeftiniji.get(moj_id, {})
                    promjene = []
                    for oid, info in trenutni_jeftiniji.items():
                        if oid not in ranije:
                            promjene.append(f"• NOVI oglas: {formatiraj_cijenu(info['cijena'])} KM — {info['link']}")
                        elif info["cijena"] < ranije[oid]:
                            promjene.append(
                                f"• SPUŠTENA cijena ({formatiraj_cijenu(ranije[oid])} -> {formatiraj_cijenu(info['cijena'])} KM) — {info['link']}"
                            )

                    if promjene:
                        alarmi.append(
                            f"🚨 {naziv}\n"
                            f"Tvoja cijena: {formatiraj_cijenu(tvoja_cijena)} KM\n"
                            f"📉 Sada: {formatiraj_broj_artikala(len(trenutni_jeftiniji))}\n"
                            + "\n".join(promjene)
                            + f"\n✏️ Uredi svoj oglas: {moj_oglas_link}"
                        )
            except Exception as e:
                izvjestaj.append(f"⚠️ {naziv} — Greška pri provjeri: {e}")
                if moj_id in prosli_jeftiniji:
                    novo_stanje_jeftinijih[moj_id] = prosli_jeftiniji[moj_id]

        browser.close()

    state["jeftiniji"] = novo_stanje_jeftinijih

    if alarmi:
        posalji_telegram("🚨 HITNA PROMJENA CIJENE NA OLX-u!\n\n" + "\n\n".join(alarmi))
        state["last_status_ts"] = now
    elif prvo_pokretanje or (now - last_status_ts) >= STATUS_INTERVAL_SEKUNDI:
        posalji_telegram("\n\n".join(izvjestaj))
        state["last_status_ts"] = now
    else:
        print("Nema novih promjena i nije prošlo 6 sati — ne šaljem poruku.")

    sacuvaj_stanje(state)


if __name__ == "__main__":
    if os.getenv("GITHUB_ACTIONS") == "true":
        pokreni_provjeru()
    else:
        while True:
            pokreni_provjeru()
            print("Čekam 1 sat do sljedeće provjere...\n")
            time.sleep(INTERVAL_SEKUNDI)
