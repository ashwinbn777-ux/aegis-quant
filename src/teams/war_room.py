from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
import json
import os
import re
import urllib.request
import uuid

from src.agents.llm_adapter import get_llm_status
from src.data.live_news import fetch_live_nse_news
from src.data.market_data import (
    SECURITY_MASTER,
    compute_indicators,
    fetch_bars_for_ticker,
)
from src.teams.five_day_scout import _evaluate_ticker_with_team, load_saved_scout
from src.teams.next_day_team import load_next_day_team


ROOT_DIR = Path(__file__).resolve().parents[2]
CHAT_FILE = (Path("/tmp/aegis_runs") if os.environ.get("VERCEL") else ROOT_DIR / "runs") / "war_room_chat.json"
BUNDLED_CHAT_FILE = ROOT_DIR / "runs" / "war_room_chat.json"
IST = timezone(timedelta(hours=5, minutes=30))

TEAM_PROFILES: dict[str, dict[str, str]] = {
    "all": {
        "id": "all",
        "handle": "@all",
        "name": "Full War Room Roundtable",
        "role": "Calls Scout, Next-Day H², Research, Risk & Finance Mentor together",
        "badge": "ALL TEAMS",
        "color": "cobalt",
    },
    "scout": {
        "id": "scout",
        "handle": "@scout",
        "name": "5-Day AI Scout Team",
        "role": "5-day tape, volume flow, support/resistance & BUY/SELL/HOLD",
        "badge": "SCOUT 5D",
        "color": "violet",
    },
    "nextday": {
        "id": "nextday",
        "handle": "@nextday",
        "name": "Next-Day Top 5 Team (H²)",
        "role": "551k-row / 500-stock Harness² picks, weights & fault lessons",
        "badge": "NEXT-DAY H²",
        "color": "emerald",
    },
    "research": {
        "id": "research",
        "handle": "@research",
        "name": "Research & Debate Desk",
        "role": "Bull vs Bear arguments + live Indian market news catalysts",
        "badge": "RESEARCH",
        "color": "cobalt",
    },
    "risk": {
        "id": "risk",
        "handle": "@risk",
        "name": "Risk & Compliance Officer",
        "role": "Position sizing, stop-loss, diversification & Indian charges",
        "badge": "RISK GATE",
        "color": "crimson",
    },
    "advisor": {
        "id": "advisor",
        "handle": "@advisor",
        "name": "Personal Finance Mentor",
        "role": "SIP, mutual funds, taxes (STCG/LTCG), P/E, RBI, FII/DII & general finance",
        "badge": "FINANCE",
        "color": "amber",
    },
}


# Common finance knowledge base for instant offline / no-API-key answers
_FINANCE_FAQ: list[tuple[tuple[str, ...], str]] = [
    (
        ("sip", "mutual fund", "index fund", "etf"),
        "**SIP vs Lump Sum & Index Funds:** A **SIP (Systematic Investment Plan)** invests a fixed amount monthly (rupee-cost averaging), which reduces timing stress and beats trying to pick exact tops/bottoms. For core long-term wealth in India, broad low-cost index funds/ETFs like **NIFTY 50** or **NIFTY Next 50** historically beat most active short-term trading after fees & taxes.",
    ),
    (
        ("tax", "stcg", "ltcg", "capital gain"),
        "**Indian Equity Capital Gains Tax (check latest Budget rules with a CA):** Short-term capital gains (**STCG**, held ≤1 year) and long-term capital gains (**LTCG**, held >1 year) on listed equity/equity mutual funds are taxed differently — plus **STT, brokerage, stamp duty, and GST** apply on every trade. Frequent daily trading creates higher fee and STCG drag than longer-term holding.",
    ),
    (
        ("p/e", "pe ratio", "eps", "roe", "valuation", "fundamental"),
        "**Key Valuation Metrics Explained:** **P/E** (`Price ÷ Earnings Per Share`) shows how many rupees you pay for ₹1 of annual profit — compare it against the stock's sector peers and its own 5-year average. **ROE** (`Return on Equity`) measures how efficiently management grows shareholder money (15%+ is generally healthy). **Debt-to-Equity** checks balance-sheet safety (lower is safer during high interest rates).",
    ),
    (
        ("position size", "risk per trade", "stop loss", "capital", "how much"),
        "**Simple Position Sizing Rule (1% Risk Rule):** On your **₹10,00,000** paper mandate, risking **1% per trade** means max loss = **₹10,000**. Formula: `Shares = Max Risk ÷ (Entry − Stop Loss)`. Example: Entry ₹1,000, Stop ₹950 (`₹50` risk/share) → max **200 shares** (`₹2,00,000` notional, capped at your 15–20% IPS limit).",
    ),
    (
        ("rbi", "repo", "inflation", "interest rate", "fii", "dii"),
        "**Macro Drivers in India:** When **RBI cuts the repo rate**, borrowing gets cheaper — typically supportive for Banks, Autos, and Real Estate. **FII (Foreign Institutional Investors)** inflows often drive large-cap rallies (NIFTY 50), while **DII (Domestic Mutual Funds / SIP flows)** provide structural cushion on dips.",
    ),
    (
        ("emergency fund", "budget", "save", "wealth", "beginner", "start"),
        "**Core Personal Finance Order:** 1) Build **6 months of living expenses** in a liquid FD/savings/liquid fund first. 2) Get adequate **term life & health insurance**. 3) Clear high-interest debt (>10–12%). 4) Invest core savings via automated **monthly SIPs** into diversified index/mutual funds. 5) Keep active stock-picking strictly to a smaller satellite allocation you can afford to learn with.",
    ),
]


def _extract_ticker_from_text(text: str) -> str | None:
    """Matches any of the 500 NIFTY 500 stocks or NIFTY 50 mentioned in user chat."""
    up = text.upper()
    if any(k in up for k in ("^NSEI", "NIFTY 50", "NIFTY50", "NIFTY")):
        return "^NSEI"

    # Match explicit SYMBOL.NS first
    m = re.search(r"\b([A-Z0-9&\-]{2,15})\.NS\b", up)
    if m:
        cand = f"{m.group(1)}.NS"
        if cand in SECURITY_MASTER:
            return cand

    # Match common NSE base symbols cleanly (prioritize longer names first)
    tokens = set(re.findall(r"[A-Z0-9&]{2,15}", up))
    stop = {
        "BUY", "SELL", "HOLD", "WHAT", "ABOUT", "TELL", "WITH", "FROM", "THIS",
        "THAT", "WILL", "TEAM", "RISK", "NEWS", "BEST", "TOP", "FIVE", "NEXT",
        "GOOD", "LOSS", "STOP", "FUND", "RATE", "HIGH", "LOW", "CALL", "ALL",
        "TALK", "HELP", "MAKE", "TODAY", "GIVE", "FIND", "INFO", "SHOW", "MORE",
        "THAN", "HAVE", "YOUR", "LIKE", "JUST", "INTO", "WHEN", "RULE", "DATA",
        "TEST", "YEAR", "DAYS", "WEEK", "BOOK", "BANK", "AUTO", "TECH", "TIME",
    }
    for tok in tokens:
        if tok in stop:
            continue
        cand = f"{tok}.NS"
        if cand in SECURITY_MASTER:
            return cand

    # Match company name substring for popular aliases
    low = text.lower()
    aliases = {
        "reliance": "RELIANCE.NS", "tata motors": "TATAMOTORS.NS", "infosys": "INFY.NS",
        "hdfc": "HDFCBANK.NS", "icici": "ICICIBANK.NS", "sbi": "SBIN.NS", "sbin": "SBIN.NS",
        "s b i n": "SBIN.NS", "state bank": "SBIN.NS", "larsen": "LT.NS", "toubro": "LT.NS",
        "l&t": "LT.NS", "airtel": "BHARTIARTL.NS", "trent": "TRENT.NS",
        "bajaj finance": "BAJFINANCE.NS", "kotak": "KOTAKBANK.NS", "wipro": "WIPRO.NS",
        "asian paint": "ASIANPAINT.NS", "sun pharma": "SUNPHARMA.NS", "titan": "TITAN.NS",
        "adani ports": "ADANIPORTS.NS", "maruti": "MARUTI.NS", "itc": "ITC.NS",
        "ntpc": "NTPC.NS", "ongc": "ONGC.NS", "cipla": "CIPLA.NS", "hal": "HAL.NS",
    }
    for k, sym in aliases.items():
        if k in low and sym in SECURITY_MASTER:
            return sym
    return None


def _compute_sip_if_mentioned(text: str) -> str | None:
    """Calculates real SIP future value if user asks e.g. 'SIP 10000 for 10 years at 12%'."""
    low = text.lower()
    if "sip" not in low:
        return None
    nums = [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", text)]
    if len(nums) < 2:
        return None
    monthly = nums[0] if nums[0] >= 100 else None
    years = nums[1] if 1 <= nums[1] <= 50 else None
    rate = nums[2] if len(nums) >= 3 and 1 <= nums[2] <= 35 else 12.0
    if not monthly or not years:
        return None
    n = int(years * 12)
    r = (rate / 100.0) / 12.0
    fv = monthly * (((1 + r) ** n - 1) / r) * (1 + r)
    invested = monthly * n
    return (
        f"**Quick SIP Math:** Investing **₹{monthly:,.0f}/month** for **{int(years)} years** at an illustrative "
        f"**{rate:.1f}%/yr** → Total invested **₹{invested:,.0f}**, estimated future value **₹{fv:,.0f}** "
        f"(gain **₹{fv - invested:,.0f}**). *Note: market returns are not guaranteed.*"
    )


def _call_gemini_team(
    team_id: str,
    user_message: str,
    context_summary: str,
    history: list[dict[str, Any]],
) -> str | None:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    profile = TEAM_PROFILES[team_id]
    recent = "\n".join(
        f"{m.get('speaker', 'User')}: {m.get('text', '')[:300]}" for m in history[-6:]
    )
    prompt = (
        f"You are {profile['name']} ({profile['handle']}) inside Aegis Quant, an Indian stock market (NSE) "
        f"and personal finance multi-agent operating system. Role: {profile['role']}.\n"
        f"Always reply in natural, easy-to-understand Kannada (ಕನ್ನಡ), keeping NSE ticker symbols and rupee figures clear.\n"
        f"Be concise, honest, and helpful. Never guarantee profits or claim to give licensed financial advice.\n"
        f"Live Real Data Context:\n{context_summary}\n\n"
        f"Recent Conversation:\n{recent}\n\n"
        f"User asks: {user_message}\n\n"
        f"Reply in 1 short focused paragraph or up to 4 crisp bullet points grounded in the live data."
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    body = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": 380},
        }
    ).encode("utf-8")
    try:
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
            .strip()
        )
    except Exception:
        return None


def _build_team_reply_data_grounded(
    team_id: str,
    user_message: str,
    ticker: str | None,
    scout_report: dict[str, Any] | None,
    news_data: dict[str, Any] | None,
    next_day: dict[str, Any],
) -> str:
    low = user_message.lower()

    if team_id == "scout":
        if scout_report:
            t = scout_report
            return (
                f"**{t['ticker']} ({t['name']})** — Live price **₹{t['price']:,.2f}** (`as_of {t['as_of']}`). "
                f"5-Day return: **{t['tape']['five_day_return_pct']:+.2f}%** (`{t['tape']['green_days']}/5` green days, "
                f"**{t['tape']['volume_bias']}** volume flow). "
                f"Verdict: **{t['outlook']} → {t['action']}** (score **{t['score']:+d}/100**, confidence **{int(t['confidence']*100)}%**). "
                f"Key levels: Support **₹{t['support_5d']:,.2f}** | Resistance **₹{t['resistance_5d']:,.2f}** | "
                f"Suggested Stop **₹{t['suggested_stop_loss']:,.2f}** | Target **₹{t['suggested_target']:,.2f}**."
            )
        saved = load_saved_scout()
        top = saved.get("top_pick")
        if top:
            return (
                f"Our latest NSE scan's #1 setup is **{top['ticker']} ({top['name']})** at **₹{top['price']:,.2f}** "
                f"(5D: **{top['tape']['five_day_return_pct']:+.2f}%**, score **{top['score']:+d}/100**, verdict **{top['action']}**). "
                "Mention any NIFTY 500 stock name (like *RELIANCE*, *TRENT*, *HAL*, or *INFY*) and I'll run a live 5-day tape check!"
            )
        return "Mention any NSE 500 stock and I'll inspect its live 5-day tape and factor scorecard."

    if team_id == "nextday":
        buys = next_day.get("tomorrow_picks", {}).get("buy", [])
        sells = next_day.get("tomorrow_picks", {}).get("sell", [])
        h2 = next_day.get("harness2", {})
        s = next_day.get("summary", {})
        b_str = ", ".join(f"**{p['ticker'].replace('.NS','')}** (+{p['est_move_pts']:.1f} pts)" for p in buys[:5])
        s_str = ", ".join(f"**{p['ticker'].replace('.NS','')}** ({p['est_move_pts']:.1f} pts)" for p in sells[:5])
        return (
            f"Trained on **{(next_day.get('total_rows_trained') or 0):,} real rows** across **{next_day.get('tickers_tested')} NIFTY 500 stocks** "
            f"(`{s.get('second_half_win_pct')}%` unseen 2025–26 win rate, `{h2.get('edits_composed')}/{h2.get('cycles_run')}` Harness² edits composed). "
            f"**Top 5 BUY:** {b_str}. **Top 5 SELL/Avoid:** {s_str}. "
            "*Note: Probabilistic picks — no AI can guarantee tomorrow's exact move.*"
        )

    if team_id == "research":
        if scout_report:
            t = scout_report
            headlines = (news_data or {}).get("articles", [])
            news_txt = (
                " | ".join(f"\"{a['title']}\" ({a['publisher']})" for a in headlines[:2])
                if headlines
                else "No breaking headline in the latest RSS window."
            )
            bull = f"5D return {t['tape']['five_day_return_pct']:+.2f}%, {t['tape']['volume_bias']} flow, RSI {t['indicators']['rsi_14']:.1f}."
            bear = t["objections"][0] if t.get("objections") else "Monitor volatility and overnight news."
            return (
                f"**Bull vs. Bear on {t['ticker']}** — **Bull case:** {bull} "
                f"**Bear case:** {bear} "
                f"**Live News:** {news_txt}"
            )
        news_mkt = fetch_live_nse_news("^NSEI", limit=3).get("articles", [])
        n_txt = " | ".join(f"\"{a['title']}\" ({a['publisher']})" for a in news_mkt) if news_mkt else "No major headlines found."
        return f"**Latest Indian Market Headlines:** {n_txt}. Ask about any specific stock (e.g. *'research TCS'*) for a full Bull vs. Bear breakdown!"

    if team_id == "risk":
        if scout_report:
            t = scout_report
            risk_per_share = max(1.0, abs(t["price"] - t["suggested_stop_loss"]))
            max_risk_inr = 10000.0  # 1% of ₹10,00,000 paper NAV
            qty_1pct = max(1, int(max_risk_inr // risk_per_share))
            qty_cap = max(1, int(150000.0 // t["price"]))  # 15% max order cap
            rec_qty = min(qty_1pct, qty_cap)
            return (
                f"**Risk Gate for {t['ticker']}** (₹10,00,000 paper mandate): "
                f"Entry **₹{t['price']:,.2f}**, Stop **₹{t['suggested_stop_loss']:,.2f}** (`₹{risk_per_share:,.2f}` risk/sh). "
                f"Under the **1% risk rule (₹10,000 max loss)** & **15% IPS order cap (₹1,50,000)**, "
                f"safe max size = **{rec_qty} shares** (**₹{rec_qty * t['price']:,.0f}** notional). "
                f"Annualized vol: **{t['indicators']['annualized_volatility']*100:.1f}%**. Remember ~0.10% round-trip STT/fees."
            )
        return (
            "**Risk Firewall Checklist (₹10,00,000 mandate):** Max **15%** per single order (₹1,50,000), "
            "max **20%** in one stock (₹2,00,000), minimum **5%** cash reserve (₹50,000), and recommended **1% risk-per-trade** (₹10,000 stop-loss budget). "
            "Mention any stock (e.g. *'size SBIN'*) and I'll calculate exact share quantity!"
        )

    # Personal Finance & General Market Mentor (@advisor)
    sip_calc = _compute_sip_if_mentioned(user_message)
    if sip_calc:
        return sip_calc

    for keywords, answer in _FINANCE_FAQ:
        if any(k in low for k in keywords):
            return answer

    if scout_report:
        return (
            f"Looking at **{scout_report['name']} ({scout_report['ticker']})**: think in terms of time horizon and risk first — "
            f"for short-term swings, use strict stop-losses (`₹{scout_report['suggested_stop_loss']:,.2f}`); "
            "for long-term wealth, combine strong business fundamentals with diversification rather than relying on one stock. "
            "Ask me about **SIPs, taxes (STCG/LTCG), P/E & ROE, RBI/FII flows, position sizing**, or any of the 500 NSE stocks!"
        )
    return (
        "Ask me **anything about finance or markets** — e.g. *'SIP 10000 for 10 years at 12%'*, "
        "*'explain STCG vs LTCG tax in India'*, *'what is P/E ratio and ROE?'*, *'how much should I invest per stock?'*, "
        "or mention any **NIFTY 500 stock** (like *RELIANCE, TRENT, HAL, INFY*) for live analysis! "
        "*(Tip: set `GEMINI_API_KEY` to upgrade every team to free-form Gemini 2.5 Flash conversation.)*"
    )


def _load_chat() -> list[dict[str, Any]]:
    for fp in (CHAT_FILE, BUNDLED_CHAT_FILE):
        if fp.exists():
            try:
                return json.loads(fp.read_text(encoding="utf-8"))
            except Exception:
                continue
    return [
        {
            "id": "welcome",
            "sender": "team",
            "team_id": "all",
            "speaker": "Aegis Quant War Room",
            "badge": "ONLINE",
            "color": "cobalt",
            "mode": get_llm_status()["mode"],
            "timestamp_ist": datetime.now(IST).strftime("%H:%M IST"),
            "text": (
                "Welcome to the **AI War Room**! You can talk to **ALL teams** (`@all`) or call any specific team: "
                "**`@scout`** (5-Day live watch), **`@nextday`** (551k-row Harness² Top 5), "
                "**`@research`** (Bull vs Bear + live news), **`@risk`** (position sizing & stop-loss), "
                "or **`@advisor`** (SIP, taxes, P/E, RBI, and any personal finance question). "
                "You can also click **🎤 Speak** to talk by voice!"
            ),
        }
    ]


def _save_chat(messages: list[dict[str, Any]]) -> None:
    CHAT_FILE.parent.mkdir(parents=True, exist_ok=True)
    CHAT_FILE.write_text(json.dumps(messages[-120:], indent=2), encoding="utf-8")


def get_war_room_state() -> dict[str, Any]:
    return {
        "teams": list(TEAM_PROFILES.values()),
        "llm_status": get_llm_status(),
        "messages": _load_chat(),
    }


def clear_war_room_chat() -> dict[str, Any]:
    if CHAT_FILE.exists():
        CHAT_FILE.unlink()
    return get_war_room_state()


def send_war_room_message(user_text: str, selected_team: str = "all") -> dict[str, Any]:
    msg = user_text.strip()
    if not msg:
        raise ValueError("Message cannot be empty")

    # Detect explicit @mention override in text
    target = selected_team.lower().strip()
    for tid in ("all", "scout", "nextday", "research", "risk", "advisor"):
        if f"@{tid}" in msg.lower():
            target = tid
            break
    if target not in TEAM_PROFILES:
        target = "all"

    messages = _load_chat()
    now_ist = datetime.now(IST).strftime("%H:%M IST")

    messages.append(
        {
            "id": f"u_{uuid.uuid4().hex[:6]}",
            "sender": "user",
            "speaker": "You",
            "timestamp_ist": now_ist,
            "text": msg,
        }
    )

    # Pull live context ONCE for any mentioned NSE ticker
    ticker = _extract_ticker_from_text(msg)
    scout_report: dict[str, Any] | None = None
    news_data: dict[str, Any] | None = None
    if ticker:
        try:
            scout_report = _evaluate_ticker_with_team(ticker)
        except Exception:
            scout_report = None
        if target in ("all", "research"):
            news_data = fetch_live_nse_news(ticker, limit=3)

    next_day = load_next_day_team()

    # Build concise real-data context for optional Gemini live mode
    ctx_parts = []
    if scout_report:
        ctx_parts.append(
            f"Live stock {scout_report['ticker']} ({scout_report['name']}): ₹{scout_report['price']}, "
            f"5D ret {scout_report['tape']['five_day_return_pct']}%, action={scout_report['action']}, "
            f"score={scout_report['score']}, support=₹{scout_report['support_5d']}, "
            f"stop=₹{scout_report['suggested_stop_loss']}, target=₹{scout_report['suggested_target']}, "
            f"RSI={scout_report['indicators']['rsi_14']}, MACD={scout_report['indicators']['macd_signal']}."
        )
    if news_data and news_data.get("articles"):
        ctx_parts.append("Live news: " + " | ".join(a["title"] for a in news_data["articles"][:3]))
    buys = [p["ticker"] for p in next_day.get("tomorrow_picks", {}).get("buy", [])[:5]]
    sells = [p["ticker"] for p in next_day.get("tomorrow_picks", {}).get("sell", [])[:5]]
    ctx_parts.append(
        f"Next-Day Harness² (551k rows) BUY: {buys}, SELL: {sells}, "
        f"OOS WR: {next_day.get('summary', {}).get('second_half_win_pct')}%."
    )
    context_summary = "\n".join(ctx_parts)

    # Which teams respond?
    if target == "all":
        responders = ["scout", "nextday", "research", "risk"]
        if any(k in msg.lower() for k in ("sip", "tax", "stcg", "ltcg", "mutual", "fund", "p/e", "roe", "rbi", "beginner", "save", "wealth", "budget", "finance", "how")):
            responders.append("advisor")
    else:
        responders = [target]

    new_replies = []
    for tid in responders:
        prof = TEAM_PROFILES[tid]
        llm_reply = _call_gemini_team(tid, msg, context_summary, messages)
        if llm_reply:
            text, mode = llm_reply, "GEMINI_LIVE"
        else:
            text = _build_team_reply_data_grounded(tid, msg, ticker, scout_report, news_data, next_day)
            mode = "DATA_GROUNDED"

        reply = {
            "id": f"t_{uuid.uuid4().hex[:6]}",
            "sender": "team",
            "team_id": tid,
            "speaker": prof["name"],
            "badge": prof["badge"],
            "color": prof["color"],
            "mode": mode,
            "ticker_context": ticker,
            "timestamp_ist": datetime.now(IST).strftime("%H:%M IST"),
            "text": text,
        }
        messages.append(reply)
        new_replies.append(reply)

    _save_chat(messages)
    return {
        "replies": new_replies,
        "messages": messages[-120:],
        "llm_status": get_llm_status(),
    }
