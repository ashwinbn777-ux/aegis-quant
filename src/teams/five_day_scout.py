from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import json
import os
import uuid

from src.data.market_data import (
    NIFTY500_TICKERS,
    OHLCVBar,
    SECURITY_MASTER,
    compute_indicators,
    fetch_bars_for_ticker,
    get_security_master,
)


ROOT_DIR = Path(__file__).resolve().parents[2]
RUNS_DIR = Path("/tmp/aegis_runs") if os.environ.get("VERCEL") else ROOT_DIR / "runs"
WATCHES_FILE = RUNS_DIR / "scout_watches.json"
BUNDLED_WATCHES_FILE = ROOT_DIR / "runs" / "scout_watches.json"

# Liquid NSE discovery universe scanned using live Yahoo Finance + local NSE CSV
SCOUT_UNIVERSE = [
    "RELIANCE.NS",
    "TCS.NS",
    "HDFCBANK.NS",
    "INFY.NS",
    "ICICIBANK.NS",
    "SBIN.NS",
    "ITC.NS",
    "LT.NS",
    "BHARTIARTL.NS",
    "KOTAKBANK.NS",
    "^NSEI",
]


def _analyze_five_day_window(bars: list[OHLCVBar]) -> dict[str, Any]:
    """Extracts the actual last 5 trading days and computes tape-level factors."""
    window = bars[-5:]
    prev_bar = bars[-6] if len(bars) >= 6 else window[0]
    avg_vol_20 = (
        sum(b.volume for b in bars[-20:]) / min(20, len(bars))
        if bars
        else 1.0
    )

    days: list[dict[str, Any]] = []
    green_days = 0
    up_vol = 0.0
    down_vol = 0.0
    higher_highs = 0
    higher_lows = 0

    for i, b in enumerate(window):
        ref_close = prev_bar.close if i == 0 else window[i - 1].close
        day_pct = ((b.close - ref_close) / ref_close) * 100.0 if ref_close > 0 else 0.0
        intraday_pct = ((b.close - b.open) / b.open) * 100.0 if b.open > 0 else 0.0
        vol_mult = (b.volume / avg_vol_20) if avg_vol_20 > 0 else 1.0
        direction = "UP" if day_pct > 0.05 else ("DOWN" if day_pct < -0.05 else "FLAT")

        if direction == "UP":
            green_days += 1
            up_vol += b.volume
        elif direction == "DOWN":
            down_vol += b.volume

        if i > 0:
            if b.high > window[i - 1].high:
                higher_highs += 1
            if b.low > window[i - 1].low:
                higher_lows += 1

        days.append(
            {
                "day_num": i + 1,
                "date": b.date,
                "open": round(b.open, 2),
                "high": round(b.high, 2),
                "low": round(b.low, 2),
                "close": round(b.close, 2),
                "change_pct": round(day_pct, 2),
                "intraday_pct": round(intraday_pct, 2),
                "volume": int(b.volume),
                "vol_ratio": round(vol_mult, 2),
                "direction": direction,
            }
        )

    five_day_ret = (
        ((window[-1].close - prev_bar.close) / prev_bar.close) * 100.0
        if prev_bar.close > 0
        else 0.0
    )
    support_5d = round(min(b.low for b in window), 2)
    resistance_5d = round(max(b.high for b in window), 2)
    vol_bias = (
        "ACCUMULATION" if up_vol > down_vol * 1.15
        else ("DISTRIBUTION" if down_vol > up_vol * 1.15 else "BALANCED")
    )

    return {
        "days": days,
        "start_date": window[0].date,
        "end_date": window[-1].date,
        "five_day_return_pct": round(five_day_ret, 2),
        "green_days": green_days,
        "red_days": 5 - green_days,
        "higher_highs": higher_highs,
        "higher_lows": higher_lows,
        "volume_bias": vol_bias,
        "support_5d": support_5d,
        "resistance_5d": resistance_5d,
    }


def _evaluate_ticker_with_team(ticker: str) -> dict[str, Any]:
    """Runs the 5-role AI Discovery & 5-Day Research Team on real market data."""
    bars, source, meta = fetch_bars_for_ticker(ticker)
    if len(bars) < 25:
        raise ValueError(f"Need at least 25 bars for {ticker}; got {len(bars)}")

    sec = get_security_master(ticker)
    ind = compute_indicators(bars)
    tape = _analyze_five_day_window(bars)
    price = ind["price"]
    curr = "₹" if sec.currency == "INR" else "$"

    # Key factor scorecard (-100 to +100)
    factors: list[dict[str, Any]] = []
    total_score = 0

    # 1. 5-Day Price Return
    r5 = tape["five_day_return_pct"]
    f1 = 20 if r5 >= 2.0 else (10 if r5 > 0.3 else (-20 if r5 <= -2.0 else (-10 if r5 < -0.3 else 0)))
    total_score += f1
    factors.append({"name": "5-Day Return", "value": f"{r5:+.2f}%", "score": f1, "signal": "BULLISH" if f1 > 0 else ("BEARISH" if f1 < 0 else "NEUTRAL")})

    # 2. 5-Day Candle Structure (Green days + HH/HL)
    struct_raw = (tape["green_days"] - tape["red_days"]) + (tape["higher_highs"] + tape["higher_lows"] - 4)
    f2 = 15 if struct_raw >= 3 else (8 if struct_raw >= 1 else (-15 if struct_raw <= -3 else (-8 if struct_raw <= -1 else 0)))
    total_score += f2
    factors.append({"name": "5-Day Structure", "value": f"{tape['green_days']}/5 up · HH {tape['higher_highs']}/4 · HL {tape['higher_lows']}/4", "score": f2, "signal": "BULLISH" if f2 > 0 else ("BEARISH" if f2 < 0 else "NEUTRAL")})

    # 3. Volume Accumulation vs Distribution
    f3 = 15 if tape["volume_bias"] == "ACCUMULATION" else (-15 if tape["volume_bias"] == "DISTRIBUTION" else 0)
    total_score += f3
    factors.append({"name": "Volume Flow (5D)", "value": f"{tape['volume_bias']} (last {ind['volume_ratio']:.2f}x avg)", "score": f3, "signal": "BULLISH" if f3 > 0 else ("BEARISH" if f3 < 0 else "NEUTRAL")})

    # 4. Moving Average Trend (SMA20 / SMA50)
    if price > ind["sma_20"] and ind["sma_20"] > ind["sma_50"]:
        f4, s4 = 20, "BULLISH"
    elif price < ind["sma_20"] and ind["sma_20"] < ind["sma_50"]:
        f4, s4 = -20, "BEARISH"
    elif price > ind["sma_20"]:
        f4, s4 = 8, "BULLISH"
    else:
        f4, s4 = -8, "BEARISH"
    total_score += f4
    factors.append({"name": "SMA 20 / 50 Trend", "value": f"{curr}{ind['sma_20']:,.2f} / {curr}{ind['sma_50']:,.2f}", "score": f4, "signal": s4})

    # 5. MACD Momentum
    f5 = 15 if ind["macd_signal"] == "bullish" else (-15 if ind["macd_signal"] == "bearish" else 0)
    total_score += f5
    factors.append({"name": "MACD Momentum", "value": f"{ind['macd']:+.2f} vs {ind['macd_signal_line']:+.2f}", "score": f5, "signal": ind["macd_signal"].upper()})

    # 6. RSI(14) Mean-Reversion / Heat Check
    rsi = ind["rsi_14"]
    if 45 <= rsi <= 65:
        f6, s6 = 15, "BULLISH"
    elif rsi > 72:
        f6, s6 = -12, "OVERBOUGHT"
    elif rsi < 30:
        f6, s6 = 8, "OVERSOLD"
    elif rsi < 45:
        f6, s6 = -10, "BEARISH"
    else:
        f6, s6 = 0, "NEUTRAL"
    total_score += f6
    factors.append({"name": "RSI(14)", "value": f"{rsi:.1f}", "score": f6, "signal": "BULLISH" if f6 > 0 else ("BEARISH" if f6 < 0 else "NEUTRAL")})

    score = max(-100, min(100, total_score))

    # Action recommendation & honest directional outlook
    if score >= 35:
        outlook, action = "LIKELY UP", "BUY"
        confidence = min(0.84, 0.56 + score / 280.0)
    elif score <= -35:
        outlook, action = "LIKELY DOWN", "SELL"
        confidence = min(0.84, 0.56 + abs(score) / 280.0)
    else:
        outlook, action = "SIDEWAYS / MIXED", "HOLD"
        confidence = round(0.50 + abs(score) / 200.0, 2)

    # Risk levels anchored to actual 5-day range + volatility
    rng = max(price * 0.025, tape["resistance_5d"] - tape["support_5d"])
    if action == "BUY":
        stop_loss = round(min(tape["support_5d"], price - 0.8 * rng), 2)
        target = round(price + 1.6 * rng, 2)
    elif action == "SELL":
        stop_loss = round(max(tape["resistance_5d"], price + 0.8 * rng), 2)
        target = round(price - 1.6 * rng, 2)
    else:
        stop_loss = tape["support_5d"]
        target = tape["resistance_5d"]

    # Devil's Advocate Objections (always lists real risks!)
    objections: list[str] = []
    if ind["annualized_volatility"] > 0.24:
        objections.append(f"Elevated 20d realized volatility ({ind['annualized_volatility']*100:.1f}%) increases whipsaw risk.")
    if rsi > 68:
        objections.append(f"RSI(14) at {rsi:.1f} is stretched near overbought territory; pullback risk before next leg up.")
    if rsi < 38:
        objections.append(f"RSI(14) at {rsi:.1f} shows persistent weakness — wait for reversal confirmation.")
    if tape["volume_bias"] == "DISTRIBUTION":
        objections.append("5-day volume was heavier on red days (distribution pattern).")
    if price < ind["sma_20"]:
        objections.append(f"Price sits below SMA20 ({curr}{ind['sma_20']:,.2f}), acting as immediate overhead resistance.")
    if price > ind["sma_50"] and ind["macd_signal"] == "bearish":
        objections.append("Divergence: price remains above SMA50 while MACD momentum has turned bearish.")
    if not objections:
        objections.append(f"No acute technical red flag on the 5-day tape; monitor close vs support {curr}{tape['support_5d']:,.2f}.")

    pe_val = meta.get("trailingPE")
    pe_str = f"Trailing P/E {pe_val:.1f}x" if pe_val else "No live P/E in quote feed"

    # Separate Role Outputs (5 Distinct AI Team Members)
    team_reports = [
        {
            "role": "Market Discovery Scout",
            "badge": "SCOUT",
            "summary": (
                f"Selected {sec.ticker} ({sec.name}) from live {sec.exchange} universe "
                f"with factor conviction score {score:+d}/100 ({source})."
            ),
        },
        {
            "role": "5-Day Tape Watcher",
            "badge": "WATCHER",
            "summary": (
                f"Watched 5 real trading days ({tape['start_date']} → {tape['end_date']}): "
                f"{tape['five_day_return_pct']:+.2f}% net move, {tape['green_days']} green / {tape['red_days']} red, "
                f"range {curr}{tape['support_5d']:,.2f}–{curr}{tape['resistance_5d']:,.2f}."
            ),
        },
        {
            "role": "Key-Factor Analyst",
            "badge": "ANALYST",
            "summary": (
                f"6-factor check complete: {tape['volume_bias']} volume flow, RSI {rsi:.1f}, "
                f"MACD {ind['macd_signal'].upper()}, vol {ind['annualized_volatility']*100:.1f}%, {pe_str}."
            ),
        },
        {
            "role": "Devil's Advocate Challenger",
            "badge": "CHALLENGER",
            "summary": objections[0],
        },
        {
            "role": "Chief Research Strategist",
            "badge": "STRATEGIST",
            "summary": (
                f"Verdict: {outlook} → Recommend {action} (score {score:+d}/100, confidence {confidence*100:.0f}%). "
                f"Watch support {curr}{tape['support_5d']:,.2f} and resistance {curr}{tape['resistance_5d']:,.2f}."
            ),
        },
    ]

    return {
        "watch_id": f"W5D_{ticker.replace('^', 'IDX_').replace('.', '_')}_{uuid.uuid4().hex[:6]}",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "ticker": sec.ticker,
        "name": sec.name,
        "exchange": sec.exchange,
        "currency": sec.currency,
        "data_source": source,
        "price": price,
        "as_of": bars[-1].date,
        "score": score,
        "outlook": outlook,
        "action": action,
        "confidence": round(confidence, 2),
        "support_5d": tape["support_5d"],
        "resistance_5d": tape["resistance_5d"],
        "suggested_stop_loss": stop_loss,
        "suggested_target": target,
        "tape": tape,
        "factors": factors,
        "objections": objections,
        "team_reports": team_reports,
        "indicators": {
            "sma_20": ind["sma_20"],
            "sma_50": ind["sma_50"],
            "rsi_14": ind["rsi_14"],
            "macd_signal": ind["macd_signal"],
            "annualized_volatility": ind["annualized_volatility"],
            "roc_20d": ind["roc_20d"],
            "pe_ratio": pe_val,
        },
        "disclaimer": "Educational research verdict based on real historical data — not guaranteed prediction or financial advice. Always verify at the Human Fiduciary Gate.",
    }


def resolve_scan_tickers(scope: str = "quick", sector: str = "") -> list[str]:
    """Resolves ticker list for quick (11), top 50/100/250, sector, or all 500 NIFTY stocks."""
    if sector.strip():
        sec_l = sector.strip().lower()
        return [
            r.ticker for r in SECURITY_MASTER.values()
            if r.ticker != "^NSEI" and r.sector.lower() == sec_l
        ]
    s = str(scope).lower().strip()
    if s in {"all", "500", "nifty500"}:
        return list(NIFTY500_TICKERS) if NIFTY500_TICKERS else list(SCOUT_UNIVERSE)
    if s in {"250", "200", "100", "50", "nifty50"}:
        n = 50 if s == "nifty50" else int(s)
        pool = list(SCOUT_UNIVERSE) + [t for t in NIFTY500_TICKERS if t not in SCOUT_UNIVERSE]
        return pool[:n]
    return list(SCOUT_UNIVERSE)


def scan_universe_and_watch(
    tickers: list[str] | None = None,
    scope: str = "quick",
    sector: str = "",
    max_workers: int = 12,
) -> dict[str, Any]:
    """Scans NSE stocks in parallel, ranks by conviction, and persists all watches."""
    targets = tickers or resolve_scan_tickers(scope=scope, sector=sector)
    results: list[dict[str, Any]] = []
    errors: list[str] = []

    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(targets) or 1))) as pool:
        future_map = {pool.submit(_evaluate_ticker_with_team, sym): sym for sym in targets}
        for fut in as_completed(future_map):
            sym = future_map[fut]
            try:
                results.append(fut.result())
            except Exception as exc:
                errors.append(f"{sym}: {exc}")

    # Rank by absolute setup strength (most actionable BUY or SELL first)
    results.sort(key=lambda r: (abs(r["score"]), r["score"]), reverse=True)

    payload = {
        "scanned_at": datetime.now(timezone.utc).isoformat(),
        "scope": scope if not sector else f"sector:{sector}",
        "universe_size": len(targets),
        "nifty500_total": len(NIFTY500_TICKERS),
        "top_pick": results[0] if results else None,
        "leaderboard": results,
        "errors": errors[:25],
        "error_count": len(errors),
    }
    WATCHES_FILE.parent.mkdir(parents=True, exist_ok=True)
    WATCHES_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def load_saved_scout() -> dict[str, Any]:
    if WATCHES_FILE.exists():
        return json.loads(WATCHES_FILE.read_text(encoding="utf-8"))
    if BUNDLED_WATCHES_FILE != WATCHES_FILE and BUNDLED_WATCHES_FILE.exists():
        return json.loads(BUNDLED_WATCHES_FILE.read_text(encoding="utf-8"))
    return scan_universe_and_watch()


def watch_single_ticker(ticker: str) -> dict[str, Any]:
    """Watches a specific user-chosen ticker over its actual last 5 trading days and saves it."""
    report = _evaluate_ticker_with_team(ticker.upper())
    current = load_saved_scout() if WATCHES_FILE.exists() else {"leaderboard": [], "errors": []}
    board = [r for r in current.get("leaderboard", []) if r.get("ticker") != report["ticker"]]
    board.insert(0, report)
    updated = {
        "scanned_at": datetime.now(timezone.utc).isoformat(),
        "universe_size": len(board),
        "top_pick": report,
        "leaderboard": board,
        "errors": current.get("errors", []),
    }
    WATCHES_FILE.parent.mkdir(parents=True, exist_ok=True)
    WATCHES_FILE.write_text(json.dumps(updated, indent=2), encoding="utf-8")
    return updated


if __name__ == "__main__":
    out = scan_universe_and_watch()
    top = out["top_pick"]
    if top:
        print(f"Scanned {len(out['leaderboard'])} real NSE tickers!")
        print(f"TOP PICK: {top['ticker']} | Score {top['score']:+d} | {top['outlook']} | ACTION: {top['action']}")
        for r in out["leaderboard"][:5]:
            print(f"  {r['ticker']:14s} | {r['price']:9,.2f} | 5D: {r['tape']['five_day_return_pct']:+6.2f}% | Score: {r['score']:+4d} | {r['outlook']:16s} | {r['action']}")
