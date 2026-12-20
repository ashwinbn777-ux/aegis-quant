from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any
import json
import math
import os
import smtplib
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from src.data.live_news import fetch_live_nse_news
from src.data.market_data import get_security_master, load_nifty_all_bars
from src.teams.next_day_team import (
    FACTOR_NAMES,
    LIQUID_NSE_BASKET,
    STATE_FILE,
    _compute_feature_matrix,
    _fetch_2y_bars,
    _score_news_sentiment,
)


ROOT_DIR = Path(__file__).resolve().parents[2]
REPORTS_DIR = Path("/tmp/aegis_reports") if os.environ.get("VERCEL") else ROOT_DIR / "reports"
IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_RECIPIENT = "marketaigodson@gmail.com"


def _fetch_macro_post_close_news(limit: int = 8) -> list[dict[str, str]]:
    """Fetches major Indian stock market / macro news after previous close via Google News IN RSS."""
    queries = [
        "NIFTY 50 OR Sensex OR FII DII market close India when:1d",
        "RBI OR SEBI OR Indian stock market impact news when:2d",
    ]
    articles: list[dict[str, str]] = []
    seen: set[str] = set()
    for q in queries:
        url = f"https://news.google.com/rss/search?q={urllib.parse.quote(q)}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 AegisQuant/1.0"})
            xml_bytes = urllib.request.urlopen(req, timeout=8).read()
            root = ET.fromstring(xml_bytes)
            for it in root.findall("./channel/item"):
                title = (it.findtext("title") or "").strip()
                key = title.lower()
                if not title or key in seen:
                    continue
                seen.add(key)
                pub_el = it.find("source")
                articles.append(
                    {
                        "title": title,
                        "publisher": (pub_el.text or "").strip() if pub_el is not None else "Google News IN",
                        "published_at": (it.findtext("pubDate") or "").strip(),
                        "link": (it.findtext("link") or "").strip(),
                    }
                )
                if len(articles) >= limit:
                    return articles
        except Exception:
            continue
    return articles


def _load_trained_harness() -> tuple[dict[str, float], dict[str, float]]:
    if STATE_FILE.exists():
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        weights = data.get("weights", {}).get("learned") or {f: 1.0 for f in FACTOR_NAMES}
        guardrails = data.get("harness2", {}).get("active_guardrails") or {
            "max_rsi_buy": 68.0,
            "min_rsi_sell": 32.0,
            "max_vol_cap": 0.35,
            "min_vol_ratio": 0.80,
        }
        return weights, guardrails
    return {f: 1.0 for f in FACTOR_NAMES}, {
        "max_rsi_buy": 68.0,
        "min_rsi_sell": 32.0,
        "max_vol_cap": 0.35,
        "min_vol_ratio": 0.80,
    }


def generate_daily_report(recipient: str = DEFAULT_RECIPIENT) -> dict[str, Any]:
    """Generates a fresh live Next-Day Top 5 BUY & SELL report + post-close major market news."""
    now_ist = datetime.now(IST)
    session_label = "Morning Pre-Market Briefing (8:00 AM IST)" if now_ist.hour < 14 else "Evening Post-Market Briefing (8:00 PM IST)"
    weights, guardrails = _load_trained_harness()

    nifty_bars = load_nifty_all_bars()
    n_ret = {
        nifty_bars[i].date: (nifty_bars[i].close - nifty_bars[i - 1].close) / nifty_bars[i - 1].close
        for i in range(1, len(nifty_bars))
        if nifty_bars[i - 1].close > 0
    }

    scored = []
    latest_date = ""
    with ThreadPoolExecutor(max_workers=10) as pool:
        fmap = {pool.submit(_fetch_2y_bars, sym): sym for sym in LIQUID_NSE_BASKET}
        for fut in as_completed(fmap):
            sym = fmap[fut]
            try:
                bars = fut.result()
                fm = _compute_feature_matrix(bars, n_ret)
                if not fm:
                    continue
                d_last = max(fm.keys())
                ft = fm[d_last]
                if d_last > latest_date:
                    latest_date = d_last
                if ft["ann_vol"] > guardrails["max_vol_cap"] or ft["vol_ratio"] < guardrails["min_vol_ratio"]:
                    continue
                score = sum(weights[f] * ft["signals"][f] for f in FACTOR_NAMES)
                scored.append((sym, score, ft))
            except Exception:
                continue

    scored.sort(key=lambda x: x[1], reverse=True)
    raw_buy = [x for x in scored if x[2]["rsi"] <= guardrails["max_rsi_buy"]][:5]
    raw_sell = [x for x in reversed(scored) if x[2]["rsi"] >= guardrails["min_rsi_sell"]][:5]

    def _enrich(sym: str, score: float, ft: dict[str, Any], side: str) -> dict[str, Any]:
        sec = get_security_master(sym)
        news = fetch_live_nse_news(sym, limit=2)
        _, sentiment = _score_news_sentiment(news["articles"])
        headline = news["articles"][0]["title"] if news["articles"] else "No major headline reported."
        pub = news["articles"][0]["publisher"] if news["articles"] else "RSS"
        link = news["articles"][0]["link"] if news["articles"] else ""
        daily_sigma = ft["ann_vol"] / math.sqrt(252.0)
        est_pts = round(ft["close"] * daily_sigma * (0.9 if side == "BUY" else -0.9), 2)
        return {
            "ticker": sym,
            "name": sec.name,
            "sector": sec.sector,
            "side": side,
            "price": ft["close"],
            "as_of": ft["date"],
            "score": round(score, 2),
            "rsi": ft["rsi"],
            "macd": ft["macd_state"],
            "vol_ratio": ft["vol_ratio"],
            "est_pts": est_pts,
            "est_pct": round((est_pts / ft["close"]) * 100.0, 2) if ft["close"] else 0.0,
            "news_sentiment": sentiment,
            "headline": headline,
            "publisher": pub,
            "link": link,
        }

    with ThreadPoolExecutor(max_workers=10) as pool:
        bf = [pool.submit(_enrich, s, sc, ft, "BUY") for s, sc, ft in raw_buy]
        sf = [pool.submit(_enrich, s, sc, ft, "SELL") for s, sc, ft in raw_sell]
        buys = sorted([f.result() for f in bf], key=lambda x: x["score"], reverse=True)
        sells = sorted([f.result() for f in sf], key=lambda x: x["score"])

    macro_news = _fetch_macro_post_close_news(limit=8)

    # Render clean Markdown report
    lines = [
        f"# Aegis Quant — Next-Day Top 5 Report",
        f"**{session_label}** | Generated: `{now_ist.strftime('%Y-%m-%d %H:%M IST')}` | Signal Date: `{latest_date}`",
        f"**Recipient:** `{recipient}`",
        "",
        "> *Research & paper-testing report using 5-year / 500-stock Harness² learned weights + live news. Not financial advice; no AI can guarantee tomorrow's stock moves.*",
        "",
        "## Top 5 BUY Picks (Expected UP)",
        "| Ticker | Close (₹) | Est. Move | RSI | MACD | News Impact | Latest Headline |",
        "| :--- | ---: | ---: | ---: | :--- | :--- | :--- |",
    ]
    for p in buys:
        lines.append(
            f"| **{p['ticker']}** | ₹{p['price']:,.2f} | +{p['est_pts']:.2f} ({p['est_pct']:+.2f}%) | "
            f"{p['rsi']} | {p['macd'].upper()} | {p['news_sentiment']} | {p['headline']} |"
        )

    lines += [
        "",
        "## Top 5 SELL / Avoid Picks (Expected DOWN)",
        "| Ticker | Close (₹) | Est. Move | RSI | MACD | News Impact | Latest Headline |",
        "| :--- | ---: | ---: | ---: | :--- | :--- | :--- |",
    ]
    for p in sells:
        lines.append(
            f"| **{p['ticker']}** | ₹{p['price']:,.2f} | {p['est_pts']:.2f} ({p['est_pct']:+.2f}%) | "
            f"{p['rsi']} | {p['macd'].upper()} | {p['news_sentiment']} | {p['headline']} |"
        )

    lines += ["", "## Major Indian Market News & Impacts (Post Previous Close)"]
    if macro_news:
        for a in macro_news:
            lines.append(f"- **{a['title']}** *({a['publisher']} — {a['published_at']})*")
    else:
        lines.append("- No major macro headlines returned in this RSS window.")

    md_text = "\n".join(lines) + "\n"

    # Render clean HTML email body
    def _rows_html(items: list[dict[str, Any]], color: str) -> str:
        return "".join(
            f"<tr>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;'><b>{p['ticker']}</b><br/><span style='color:#64748b;font-size:11px;'>{p['name']}</span></td>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;text-align:right;font-family:monospace;'>₹{p['price']:,.2f}</td>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;text-align:right;color:{color};font-family:monospace;'><b>{p['est_pts']:+.2f}</b> ({p['est_pct']:+.2f}%)</td>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;'>{p['news_sentiment']}</td>"
            f"<td style='padding:8px;border-bottom:1px solid #e2e8f0;font-size:12px;'>{p['headline']}</td>"
            f"</tr>"
            for p in items
        )

    macro_html = "".join(
        f"<li style='margin-bottom:6px;'><a href='{a['link']}' style='color:#2563eb;text-decoration:none;'><b>{a['title']}</b></a> <span style='color:#64748b;font-size:11px;'>({a['publisher']})</span></li>"
        for a in macro_news
    ) or "<li>No major macro headlines returned.</li>"

    html_text = f"""<!doctype html><html><body style="font-family:Inter,Arial,sans-serif;background:#f5f7fb;padding:20px;color:#0f172a;">
      <div style="max-width:760px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;padding:22px;">
        <h2 style="margin:0 0 4px;">Aegis Quant — Next-Day Top 5 Report</h2>
        <div style="color:#64748b;font-size:13px;margin-bottom:14px;">{session_label} · {now_ist.strftime('%Y-%m-%d %H:%M IST')} · Signal Date: {latest_date}</div>
        <div style="background:#fffbeb;border-left:4px solid #d97706;padding:10px 12px;font-size:12px;color:#78350f;margin-bottom:18px;">
          Trained on 551,643 real rows (500 NSE stocks × 5 years) with Harness². Probabilistic research only — not guaranteed moves or financial advice.
        </div>
        <h3 style="color:#059669;margin-bottom:6px;">Top 5 BUY Picks (Expected UP)</h3>
        <table style="width:100%;border-collapse:collapse;font-size:13px;margin-bottom:18px;">
          <thead><tr style="background:#f8fafc;text-align:left;"><th style="padding:8px;">Stock</th><th style="padding:8px;text-align:right;">Close</th><th style="padding:8px;text-align:right;">Est. Move</th><th style="padding:8px;">News</th><th style="padding:8px;">Headline</th></tr></thead>
          <tbody>{_rows_html(buys, '#059669')}</tbody>
        </table>
        <h3 style="color:#dc2626;margin-bottom:6px;">Top 5 SELL / Avoid Picks (Expected DOWN)</h3>
        <table style="width:100%;border-collapse:collapse;font-size:13px;margin-bottom:18px;">
          <thead><tr style="background:#f8fafc;text-align:left;"><th style="padding:8px;">Stock</th><th style="padding:8px;text-align:right;">Close</th><th style="padding:8px;text-align:right;">Est. Move</th><th style="padding:8px;">News</th><th style="padding:8px;">Headline</th></tr></thead>
          <tbody>{_rows_html(sells, '#dc2626')}</tbody>
        </table>
        <h3 style="color:#2563eb;margin-bottom:6px;">Major Market News &amp; Impacts (Post Previous Close)</h3>
        <ul style="font-size:13px;padding-left:18px;margin-top:4px;">{macro_html}</ul>
      </div>
    </body></html>"""

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = now_ist.strftime("%Y-%m-%d_%H%M")
    md_path = REPORTS_DIR / f"daily_report_{stamp}.md"
    html_path = REPORTS_DIR / f"daily_report_{stamp}.html"
    md_path.write_text(md_text, encoding="utf-8")
    html_path.write_text(html_text, encoding="utf-8")

    # Optional direct SMTP email send if user configures SMTP_USER + SMTP_APP_PASSWORD
    email_status = "SAVED_LOCAL_ONLY (connect Gmail plugin or set SMTP_USER/SMTP_APP_PASSWORD to email)"
    smtp_user = os.environ.get("SMTP_USER", "").strip()
    smtp_pass = os.environ.get("SMTP_APP_PASSWORD", "").strip()
    smtp_host = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip()
    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    if smtp_user and smtp_pass:
        try:
            msg = EmailMessage()
            msg["Subject"] = f"Aegis Quant Next-Day Top 5 Report ({now_ist.strftime('%d %b %Y %H:%M IST')})"
            msg["From"] = smtp_user
            msg["To"] = recipient
            msg.set_content(md_text)
            msg.add_alternative(html_text, subtype="html")
            with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
                server.starttls()
                server.login(smtp_user, smtp_pass)
                server.send_message(msg)
            email_status = f"SENT_VIA_SMTP to {recipient}"
        except Exception as exc:
            email_status = f"SMTP_ERROR: {exc}"

    return {
        "generated_at_ist": now_ist.strftime("%Y-%m-%d %H:%M:%S IST"),
        "recipient": recipient,
        "signal_date": latest_date,
        "md_path": str(md_path),
        "html_path": str(html_path),
        "buy_count": len(buys),
        "sell_count": len(sells),
        "macro_news_count": len(macro_news),
        "email_status": email_status,
    }


if __name__ == "__main__":
    res = generate_daily_report()
    print(json.dumps(res, indent=2))
