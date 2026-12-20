from __future__ import annotations

from typing import Any
import json
import os
import urllib.request


def get_llm_status() -> dict[str, Any]:
    has_key = bool(os.environ.get("GEMINI_API_KEY", "").strip())
    return {
        "provider": "gemini",
        "model": os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
        "configured": has_key,
        "mode": "GEMINI_LIVE" if has_key else "DETERMINISTIC_FALLBACK",
        "note": (
            "GEMINI_API_KEY detected — AI debate uses live Gemini reasoning."
            if has_key
            else "Set GEMINI_API_KEY env var to enable live Gemini LLM synthesis on top of real news & OHLCV data."
        ),
    }


def generate_gemini_research_memo(
    ticker: str,
    outlook: str,
    action: str,
    score: int,
    indicators: dict[str, Any],
    five_day_tape: dict[str, Any],
    articles: list[dict[str, str]],
) -> dict[str, Any]:
    """Optional real Gemini API synthesis combining quantitative 5-day tape + live news headlines."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")

    if not api_key:
        headline_hint = (
            f"Latest live headline: \"{articles[0]['title']}\" ({articles[0]['publisher']})."
            if articles
            else "No catalyst headlines returned in this RSS window."
        )
        return {
            "mode": "DETERMINISTIC_FALLBACK",
            "model": "none",
            "memo": (
                f"Deterministic brief for {ticker}: 5-day return {five_day_tape['five_day_return_pct']:+.2f}%, "
                f"factor score {score:+d}/100 ({outlook} → {action}). {headline_hint} "
                "Add GEMINI_API_KEY to unlock live multi-perspective LLM news & catalyst reasoning."
            ),
        }

    news_block = "\n".join(
        f"- {a['title']} ({a['publisher']}, {a['published_at']})" for a in articles[:6]
    ) or "- No recent catalyst headlines found."

    prompt = (
        f"You are an institutional Indian equity (NSE) research strategist. "
        f"Give a concise 4-sentence Bull vs Bear synthesis for {ticker} grounded ONLY in this real data:\n"
        f"- Quantitative Verdict: {outlook} -> {action} (score {score:+d}/100)\n"
        f"- 5-Day Return: {five_day_tape['five_day_return_pct']:+.2f}%, Green Days: {five_day_tape['green_days']}/5, Volume Bias: {five_day_tape['volume_bias']}\n"
        f"- Technicals: SMA20={indicators.get('sma_20')}, SMA50={indicators.get('sma_50')}, RSI14={indicators.get('rsi_14')}, MACD={indicators.get('macd_signal')}, Vol={indicators.get('annualized_volatility')}\n"
        f"- Recent Live News Headlines:\n{news_block}\n\n"
        f"Highlight 1 key upside catalyst, 1 concrete downside risk from the news/technicals, and remind the reader this is research only (not financial advice)."
    )

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    body = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 260},
        }
    ).encode("utf-8")

    try:
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
            .strip()
        )
        return {
            "mode": "GEMINI_LIVE",
            "model": model,
            "memo": text or "Gemini returned an empty response.",
        }
    except Exception as exc:
        return {
            "mode": "GEMINI_ERROR_FALLBACK",
            "model": model,
            "memo": f"Gemini API call failed ({exc}); using deterministic quantitative verdict ({outlook} → {action}).",
        }
