# Web-Dienste für den Sprachassistenten
# Wetter, Aktien, Nachrichten – mit KI-Unterstüzunzung für Optimierung der Ergebnisse entwickelt.
# Verwendete APIs und Bibliotheken:
#   Open-Meteo (Wetter):  https://open-meteo.com/en/docs
#   feedparser (RSS):     https://feedparser.readthedocs.io/en/latest/
#   BeautifulSoup4:       https://www.crummy.com/software/BeautifulSoup/bs4/doc/

import requests
import feedparser
import re
from bs4 import BeautifulSoup


# Wettercodes der Open-Meteo API – vollständige Liste unter open-meteo.com/en/docs
WETTER_CODES = {
    0: "Klar", 1: "Meist klar", 2: "Teilweise bewoelkt", 3: "Bewoelkt",
    45: "Neblig", 48: "Neblig", 51: "Leichter Nieselregen", 53: "Nieselregen",
    61: "Leichter Regen", 63: "Regen", 65: "Starker Regen",
    71: "Leichter Schnee", 73: "Schnee", 75: "Starker Schnee",
    80: "Regenschauer", 81: "Regenschauer", 95: "Gewitter"
}


def get_wetter(stadt: str) -> str:
    try:
        # Erst Koordinaten holen, dann Wetterdaten – Open-Meteo braucht Lat/Lon
        geo = requests.get(
            f"https://geocoding-api.open-meteo.com/v1/search?name={stadt.replace(' ', '+')}&count=1&language=de",
            timeout=8).json()
        lat = geo["results"][0]["latitude"]
        lon = geo["results"][0]["longitude"]

        w = requests.get(
            f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
            f"&current=temperature_2m,wind_speed_10m,weather_code"
            f"&daily=temperature_2m_max,temperature_2m_min&timezone=Europe/Berlin&forecast_days=2",
            timeout=8).json()

        temp   = w["current"]["temperature_2m"]
        wind   = w["current"]["wind_speed_10m"]
        beschr = WETTER_CODES.get(w["current"]["weather_code"], "Unbekannt")
        min_t  = w["daily"]["temperature_2m_min"][1]
        max_t  = w["daily"]["temperature_2m_max"][1]

        return (f"In {stadt.title()} sind es {temp} Grad, {beschr}, Wind {wind} km/h. "
                f"Morgen {min_t} bis {max_t} Grad.")
    except Exception:
        return "Wetter nicht verfuegbar."


def stadt_aus_text(t: str) -> str:
    # Alles nach dem Wort "wetter" nehmen und Füllwörter rausfiltern
    nach = re.sub(r'.*?wetter', '', t).strip()
    for fw in ['in','im','fuer','ist','sind','wird','wie','heute','morgen',
               'jetzt','gerade','das','die','der','bitte']:
        nach = re.sub(rf'\b{fw}\b', '', nach)
    nach = re.sub(r'[?.,!\s]+', ' ', nach).strip()
    return nach.title() if nach else 'Hamburg'


# Deutschen Firmennamen zu Börsenkürzel zuordnen
TICKER_MAP = {
    'apple':'AAPL', 'appel':'AAPL', 'microsoft':'MSFT', 'google':'GOOGL',
    'alphabet':'GOOGL', 'amazon':'AMZN', 'tesla':'TSLA', 'nvidia':'NVDA',
    'nvidea':'NVDA', 'meta':'META', 'netflix':'NFLX', 'intel':'INTC',
    'amd':'AMD', 'spotify':'SPOT', 'volkswagen':'VOW3.DE', 'vw':'VOW3.DE',
    'bmw':'BMW.DE', 'siemens':'SIE.DE', 'sap':'SAP.DE', 'bayer':'BAYN.DE',
    'bitcoin':'BTC-USD', 'ethereum':'ETH-USD',
}


def get_aktie(ticker: str) -> str:
    try:
        r    = requests.get(f"https://finviz.com/quote.ashx?t={ticker.upper()}",
                            headers={'User-Agent': 'Mozilla/5.0'}, timeout=8)
        # BeautifulSoup parst den HTML-Quelltext und sucht die Kurszelle
        soup   = BeautifulSoup(r.text, 'lxml')
        zellen = soup.find_all('td', class_='snapshot-td2')
        for i, td in enumerate(zellen):
            if 'Price' in td.text:
                return f"{ticker.upper()} steht aktuell bei {zellen[i+1].text.strip()} Dollar."
        return f"Kurs fuer {ticker.upper()} nicht gefunden."
    except Exception:
        return "Aktienkurs nicht verfuegbar."


def get_news(thema: str = "", anzahl: int = 3) -> str:
    try:
        # Bei einem Thema Suchfeed nutzen, sonst allgemeine Top-News
        if thema:
            url = f"https://news.google.com/rss/search?q={thema.replace(' ','+')}&hl=de&gl=DE&ceid=DE:de"
        else:
            url = "https://news.google.com/rss?hl=de&gl=DE&ceid=DE:de"
        feed  = feedparser.parse(url)
        # Quellenangabe am Ende jedes Titels abschneiden (z.B. "- Spiegel Online")
        titel = [re.sub(r'\s*-\s*[^-]+$', '', e.title).strip()
                 for e in feed.entries[:anzahl]]
        return "Aktuelle Nachrichten: " + ". ".join(titel) + "." if titel else "Keine Nachrichten."
    except Exception:
        return "Nachrichten nicht verfuegbar."


def web_suche(text: str):
    """Erkennt ob die Anfrage Wetter, Aktien oder News betrifft und gibt direkt ein Ergebnis zurück."""
    t = text.lower()

    if 'wetter' in t:
        stadt = stadt_aus_text(t)
        print(f">>> Wetter: {stadt}")
        return get_wetter(stadt)

    # Verschiedene Formulierungen für Aktienanfragen abdecken
    m = re.search(
        r'([a-züöäß]+)\s*aktien?|([a-züöäß]+)\s+(?:kurs|preis|wert|stand)|'
        r'(?:kurs|preis|wert|stand)\s+(?:von\s+)?([a-züöäß]+)|'
        r'wie\s+(?:steht|stehen|ist)\s+(?:die\s+)?([a-züöäß\s\-]+?)\s*(?:aktien?)?(?:\?|$)', t)
    if m:
        name   = next((g for g in m.groups() if g), '').strip()
        name   = re.sub(r'[-\s]*(aktien?|kurs|preis|wert)', '', name).strip()
        ticker = TICKER_MAP.get(name, name.upper())
        print(f">>> Aktie: {ticker}")
        return get_aktie(ticker)

    if re.search(r'news|nachrichten|aktuell|neuigkeiten|schlagzeilen', t):
        m     = re.search(r'(?:news|nachrichten|aktuell|neuigkeiten|schlagzeilen)'
                          r'\s+(?:über|zu|von)?\s*([a-züöäß\s]+?)(?:\?|$)', t)
        thema = m.group(1).strip() if m and m.group(1) else ''
        print(f">>> News: {thema or 'Top-News'}")
        return get_news(thema)

    return None
