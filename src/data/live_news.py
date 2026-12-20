from __future__ import annotations

from typing import Any
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from src.data.market_data import get_security_master


_NOISE_PATTERNS = (
    "share price today",
    "live nse:",
    "stock price, news, quote & history",
    "share price - live",
)


def fetch_live_nse_news(ticker: str, limit: int = 6) -> dict[str, Any]:
    """Fetches real recent news headlines for an Indian NSE stock via Google News India RSS."""
    sec = get_security_master(ticker)
    query_name = sec.name.replace("Ltd.", "").replace("Index (NSE CSV + Yahoo)", "").strip()
    if ticker.upper() == "^NSEI":
        query = 'NIFTY 50 India market news when:7d'
    else:
        query = f'"{query_name}" (earnings OR results OR news OR SEBI OR RBI OR order OR deal OR target) when:14d'

    encoded = urllib.parse.quote(query)
    url = f"https://news.google.com/rss/search?q={encoded}&hl=en-IN&gl=IN&ceid=IN:en"

    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AegisQuant/1.0"},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            xml_bytes = resp.read()
        root = ET.fromstring(xml_bytes)
        items = root.findall("./channel/item")
    except Exception as exc:
        return {
            "ticker": ticker.upper(),
            "source": "GOOGLE_NEWS_RSS_IN",
            "status": "ERROR",
            "error": str(exc),
            "articles": [],
        }

    articles: list[dict[str, str]] = []
    seen: set[str] = set()
    for it in items:
        raw_title = (it.findtext("title") or "").strip()
        if not raw_title:
            continue
        low = raw_title.lower()
        if any(p in low for p in _NOISE_PATTERNS):
            continue
        # Strip trailing " - Publisher" for clean headline + source extraction
        source_el = it.find("source")
        publisher = (source_el.text or "").strip() if source_el is not None else ""
        title = re.sub(r"\s+-\s+[^-]+$", "", raw_title).strip() if publisher else raw_title
        key = title.lower()
        if key in seen:
            continue
        seen.add(key)

        articles.append(
            {
                "title": title,
                "publisher": publisher or "Google News IN",
                "published_at": (it.findtext("pubDate") or "").strip(),
                "link": (it.findtext("link") or "").strip(),
            }
        )
        if len(articles) >= limit:
            break

    return {
        "ticker": ticker.upper(),
        "source": "GOOGLE_NEWS_RSS_IN",
        "status": "OK",
        "error": None,
        "articles": articles,
    }
