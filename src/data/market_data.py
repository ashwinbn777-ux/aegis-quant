from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import csv
import json
import math
import urllib.parse
import urllib.request

from src.schemas.models import MarketSnapshot, SecurityMasterRecord


ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "data"
TRAIN_CSV = DATA_DIR / "NIFTY50_2024_2025.csv"
TEST_CSV = DATA_DIR / "NIFTY50_2025_2026.csv"
NIFTY500_CSV = DATA_DIR / "ind_nifty500list.csv"


@dataclass(frozen=True)
class OHLCVBar:
    date: str          # ISO YYYY-MM-DD
    open: float
    high: float
    low: float
    close: float
    volume: float
    turnover_cr: float | None = None


SECURITY_MASTER: dict[str, SecurityMasterRecord] = {
    "^NSEI": SecurityMasterRecord(
        ticker="^NSEI",
        name="NIFTY 50 Index (NSE CSV + Yahoo)",
        exchange="NSE",
        currency="INR",
        sector="Broad Market Index",
    ),
    "RELIANCE.NS": SecurityMasterRecord(
        ticker="RELIANCE.NS",
        name="Reliance Industries Ltd.",
        exchange="NSE",
        currency="INR",
        sector="Energy & Telecom",
    ),
    "TCS.NS": SecurityMasterRecord(
        ticker="TCS.NS",
        name="Tata Consultancy Services",
        exchange="NSE",
        currency="INR",
        sector="IT Services",
    ),
    "HDFCBANK.NS": SecurityMasterRecord(
        ticker="HDFCBANK.NS",
        name="HDFC Bank Ltd.",
        exchange="NSE",
        currency="INR",
        sector="Banking & Financials",
    ),
    "INFY.NS": SecurityMasterRecord(
        ticker="INFY.NS",
        name="Infosys Ltd.",
        exchange="NSE",
        currency="INR",
        sector="IT Services",
    ),
    "ICICIBANK.NS": SecurityMasterRecord(
        ticker="ICICIBANK.NS",
        name="ICICI Bank Ltd.",
        exchange="NSE",
        currency="INR",
        sector="Banking & Financials",
    ),
    "SBIN.NS": SecurityMasterRecord(
        ticker="SBIN.NS",
        name="State Bank of India",
        exchange="NSE",
        currency="INR",
        sector="Banking & Financials",
    ),
    "LT.NS": SecurityMasterRecord(
        ticker="LT.NS",
        name="Larsen & Toubro Ltd.",
        exchange="NSE",
        currency="INR",
        sector="Infrastructure & Engineering",
    ),
    "ITC.NS": SecurityMasterRecord(
        ticker="ITC.NS",
        name="ITC Ltd.",
        exchange="NSE",
        currency="INR",
        sector="FMCG & Consumer",
    ),
    "BHARTIARTL.NS": SecurityMasterRecord(
        ticker="BHARTIARTL.NS",
        name="Bharti Airtel Ltd.",
        exchange="NSE",
        currency="INR",
        sector="Telecom",
    ),
    "KOTAKBANK.NS": SecurityMasterRecord(
        ticker="KOTAKBANK.NS",
        name="Kotak Mahindra Bank Ltd.",
        exchange="NSE",
        currency="INR",
        sector="Banking & Financials",
    ),
}


def _load_nifty500_into_security_master() -> list[str]:
    """Loads all 500 official NIFTY 500 constituents into SECURITY_MASTER."""
    tickers: list[str] = []
    if not NIFTY500_CSV.exists():
        return tickers
    with NIFTY500_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            sym = (row.get("Symbol") or "").strip().upper()
            name = (row.get("Company Name") or "").strip()
            sector = (row.get("Industry") or "Equity").strip()
            if not sym:
                continue
            yf_ticker = f"{sym}.NS"
            tickers.append(yf_ticker)
            SECURITY_MASTER[yf_ticker] = SecurityMasterRecord(
                ticker=yf_ticker,
                name=name or sym,
                exchange="NSE",
                currency="INR",
                sector=sector or "Equity",
            )
    return tickers


NIFTY500_TICKERS: list[str] = _load_nifty500_into_security_master()


def list_universe(
    query: str = "",
    sector: str = "",
    limit: int = 500,
) -> dict[str, Any]:
    """Returns searchable/filterable NSE 500 universe metadata."""
    q = query.strip().lower()
    sec_filter = sector.strip().lower()
    all_records = list(SECURITY_MASTER.values())
    sectors = sorted({r.sector for r in all_records if r.sector})

    filtered = []
    for r in all_records:
        if sec_filter and r.sector.lower() != sec_filter:
            continue
        if q and q not in r.ticker.lower() and q not in r.name.lower() and q not in r.sector.lower():
            continue
        filtered.append(r.model_dump())

    filtered.sort(key=lambda x: (0 if x["ticker"] == "^NSEI" else 1, x["ticker"]))
    return {
        "total": len(all_records),
        "nifty500_count": len(NIFTY500_TICKERS),
        "matched": len(filtered),
        "sectors": sectors,
        "stocks": filtered[: max(1, limit)],
    }


def get_security_master(ticker: str) -> SecurityMasterRecord:
    symbol = ticker.upper()
    if symbol in SECURITY_MASTER:
        return SECURITY_MASTER[symbol]
    currency = "INR" if symbol.endswith(".NS") or symbol.endswith(".BO") or symbol == "^NSEI" else "USD"
    return SecurityMasterRecord(
        ticker=symbol,
        name=symbol,
        exchange="NSE" if currency == "INR" else "US",
        currency=currency,
        sector="Equity",
    )


def _parse_nse_date(raw: str) -> str:
    s = raw.strip()
    for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError(f"Unrecognized date format in CSV: {raw!r}")


def _to_float(raw: str | None) -> float:
    if raw is None:
        return 0.0
    cleaned = raw.strip().replace(",", "").replace('"', "")
    if cleaned in ("", "-", "N/A"):
        return 0.0
    return float(cleaned)


def load_nse_csv(path: Path) -> list[OHLCVBar]:
    """Reads an official NSE historical CSV (handles trailing spaces & reverse date order)."""
    if not path.exists():
        raise FileNotFoundError(f"Real NSE CSV not found: {path}")

    bars: list[OHLCVBar] = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            norm = {k.strip(): v for k, v in row.items() if k is not None}
            date_raw = norm.get("Date") or norm.get("date")
            if not date_raw:
                continue
            turnover_raw = norm.get("Turnover (₹ Cr)") or norm.get("Turnover (Rs Cr)")
            bars.append(
                OHLCVBar(
                    date=_parse_nse_date(date_raw),
                    open=_to_float(norm.get("Open")),
                    high=_to_float(norm.get("High")),
                    low=_to_float(norm.get("Low")),
                    close=_to_float(norm.get("Close")),
                    volume=_to_float(norm.get("Shares Traded") or norm.get("Volume")),
                    turnover_cr=_to_float(turnover_raw) if turnover_raw else None,
                )
            )
    bars.sort(key=lambda b: b.date)
    return bars


def load_nifty_all_bars() -> list[OHLCVBar]:
    """Merges both user-supplied NIFTY 50 CSVs chronologically with deduplication."""
    by_date: dict[str, OHLCVBar] = {}
    for p in (TRAIN_CSV, TEST_CSV):
        if p.exists():
            for bar in load_nse_csv(p):
                by_date[bar.date] = bar
    return [by_date[d] for d in sorted(by_date)]


def fetch_yahoo_bars(ticker: str, range_str: str = "1y") -> tuple[list[OHLCVBar], dict[str, Any]]:
    """Fetches real daily OHLCV bars from Yahoo Finance chart API (stdlib only)."""
    encoded = urllib.parse.quote(ticker, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range={range_str}&interval=1d"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AegisQuant/1.0",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    result = payload.get("chart", {}).get("result")
    if not result:
        raise ValueError(f"No Yahoo Finance data returned for {ticker}")

    entry = result[0]
    meta = entry.get("meta", {})
    timestamps = entry.get("timestamp") or []
    quote = (entry.get("indicators", {}).get("quote") or [{}])[0]

    bars: list[OHLCVBar] = []
    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []
    vols = quote.get("volume") or []

    for i, ts in enumerate(timestamps):
        c = closes[i] if i < len(closes) else None
        if c is None:
            continue
        dt = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        o = opens[i] if i < len(opens) and opens[i] is not None else c
        h = highs[i] if i < len(highs) and highs[i] is not None else c
        l = lows[i] if i < len(lows) and lows[i] is not None else c
        v = vols[i] if i < len(vols) and vols[i] is not None else 0.0
        bars.append(OHLCVBar(date=dt, open=float(o), high=float(h), low=float(l), close=float(c), volume=float(v)))

    bars.sort(key=lambda b: b.date)
    return bars, meta


def _ema_series(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    k = 2.0 / (period + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def compute_rsi(closes: list[float], period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0
    gains = []
    losses = []
    for i in range(1, len(closes)):
        delta = closes[i] - closes[i - 1]
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


def compute_macd_state(closes: list[float]) -> tuple[float, float, str]:
    if len(closes) < 35:
        return 0.0, 0.0, "neutral"
    ema12 = _ema_series(closes, 12)
    ema26 = _ema_series(closes, 26)
    macd_line = [a - b for a, b in zip(ema12, ema26)]
    signal_line = _ema_series(macd_line, 9)
    hist = macd_line[-1] - signal_line[-1]
    prev_hist = macd_line[-2] - signal_line[-2]
    if hist > 0 and macd_line[-1] >= signal_line[-1]:
        state = "bullish"
    elif hist < 0 and macd_line[-1] <= signal_line[-1]:
        state = "bearish"
    elif hist > prev_hist:
        state = "bullish"
    else:
        state = "neutral"
    return round(macd_line[-1], 2), round(signal_line[-1], 2), state


def compute_indicators(bars: list[OHLCVBar]) -> dict[str, Any]:
    """Computes real point-in-time indicators strictly from provided historical bars."""
    if len(bars) < 2:
        raise ValueError("Need at least 2 OHLCV bars to compute indicators.")

    closes = [b.close for b in bars]
    volumes = [b.volume for b in bars]
    price = closes[-1]
    prev_close = closes[-2]
    sma20 = sum(closes[-20:]) / min(20, len(closes))
    sma50 = sum(closes[-50:]) / min(50, len(closes))
    rsi14 = compute_rsi(closes, 14)
    macd_val, macd_sig_val, macd_state = compute_macd_state(closes)

    # 20-day annualized realized volatility
    rets = []
    window = closes[-21:]
    for i in range(1, len(window)):
        if window[i - 1] > 0:
            rets.append((window[i] - window[i - 1]) / window[i - 1])
    if len(rets) >= 2:
        mean_r = sum(rets) / len(rets)
        var = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1)
        ann_vol = math.sqrt(var) * math.sqrt(252)
    else:
        ann_vol = 0.15

    # Volume surge ratio vs 20-day average
    avg_vol20 = sum(volumes[-20:]) / min(20, len(volumes))
    vol_ratio = (volumes[-1] / avg_vol20) if avg_vol20 > 0 else 1.0

    # 20-day momentum / Rate of Change
    roc20 = ((price - closes[-21]) / closes[-21]) if len(closes) >= 21 and closes[-21] > 0 else ((price - closes[0]) / closes[0])

    # 52-bar/50-bar trailing return proxy & drawdown
    high_50 = max(b.high for b in bars[-50:])
    dd_50 = (price - high_50) / high_50 if high_50 > 0 else 0.0

    # Honest price-derived momentum/breadth score (-1 to +1)
    trend_score = 0.35 if price > sma20 else -0.35
    trend_score += 0.25 if price > sma50 else -0.25
    rsi_score = max(-0.4, min(0.4, (rsi14 - 50.0) / 50.0))
    sentiment_score = round(max(-1.0, min(1.0, trend_score + rsi_score)), 2)

    return {
        "price": round(price, 2),
        "prev_close": round(prev_close, 2),
        "sma_20": round(sma20, 2),
        "sma_50": round(sma50, 2),
        "rsi_14": rsi14,
        "macd": macd_val,
        "macd_signal_line": macd_sig_val,
        "macd_signal": macd_state,
        "annualized_volatility": round(ann_vol, 4),
        "volume_ratio": round(vol_ratio, 2),
        "roc_20d": round(roc20, 4),
        "drawdown_from_50d_high": round(dd_50, 4),
        "sentiment_score": sentiment_score,
        "turnover_cr": bars[-1].turnover_cr,
        "daily_change_pct": round((price - prev_close) / prev_close, 4) if prev_close else 0.0,
    }


def fetch_bars_for_ticker(ticker: str, as_of: str | None = None) -> tuple[list[OHLCVBar], str, dict[str, Any]]:
    """Loads real bars from NSE CSV (for ^NSEI / NIFTY50) or live Yahoo Finance API."""
    symbol = ticker.upper()
    meta: dict[str, Any] = {}
    if symbol in {"^NSEI", "NIFTY50", "NIFTY 50"}:
        bars = load_nifty_all_bars()
        source = "NSE_CSV (2024–2026)"
    else:
        bars, meta = fetch_yahoo_bars(symbol, range_str="1y")
        source = "YAHOO_FINANCE_LIVE"

    if as_of:
        bars = [b for b in bars if b.date <= as_of]
    if len(bars) < 2:
        raise ValueError(f"Insufficient point-in-time data for {symbol} as_of={as_of}")
    return bars, source, meta


def fetch_point_in_time_snapshot(ticker: str, as_of: str | None = None) -> MarketSnapshot:
    """Returns a real, timestamp-locked MarketSnapshot computed from NSE CSV or Yahoo Finance."""
    symbol = ticker.upper()
    bars, source, meta = fetch_bars_for_ticker(symbol, as_of=as_of)
    ind = compute_indicators(bars)
    sec = get_security_master(symbol)

    latest_date = bars[-1].date
    daily_pct = ind["daily_change_pct"]
    turnover_note = f"Turnover ₹{ind['turnover_cr']:,.1f} Cr" if ind["turnover_cr"] else f"Vol ratio {ind['volume_ratio']:.2f}x avg"
    headlines = [
        f"{sec.name} closed at {ind['price']:,.2f} ({daily_pct:+.2%}) on {latest_date} [{source}].",
        f"20-day momentum {ind['roc_20d']:+.2%} | Drawdown from 50d high {ind['drawdown_from_50d_high']:+.2%} | {turnover_note}.",
        f"MACD ({ind['macd']:+.2f} vs signal {ind['macd_signal_line']:+.2f}) signals {ind['macd_signal'].upper()}; RSI(14)={ind['rsi_14']:.1f}.",
    ]

    # Real annual return proxy from loaded history (for the Fundamental/Trend card)
    lookback = min(250, len(bars) - 1)
    yoy_ret = (bars[-1].close - bars[-1 - lookback].close) / bars[-1 - lookback].close

    return MarketSnapshot(
        ticker=symbol,
        as_of=latest_date,
        price=ind["price"],
        prev_close=ind["prev_close"],
        pe_ratio=float(meta.get("trailingPE") or 0.0),
        revenue_growth_yoy=round(yoy_ret, 4),
        profit_margin=round(max(-0.5, min(0.5, ind["roc_20d"])), 4),
        rsi_14=ind["rsi_14"],
        sma_20=ind["sma_20"],
        sma_50=ind["sma_50"],
        macd_signal=ind["macd_signal"],  # type: ignore[arg-type]
        annualized_volatility=ind["annualized_volatility"],
        sentiment_score=ind["sentiment_score"],
        news_headlines=headlines,
        macro_note=f"Real market data ({sec.exchange}, {sec.currency}) · {len(bars)} trading days loaded.",
        currency=sec.currency,
        data_source=source,
        turnover_cr=ind["turnover_cr"],
        volume_ratio=ind["volume_ratio"],
        roc_20d=ind["roc_20d"],
    )
