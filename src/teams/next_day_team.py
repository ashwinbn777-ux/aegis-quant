from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import json
import math
import os
import urllib.parse
import urllib.request

from src.data.live_news import fetch_live_nse_news
from src.data.market_data import OHLCVBar, get_security_master, load_nifty_all_bars


ROOT_DIR = Path(__file__).resolve().parents[2]
_WRITABLE_RUNS = Path("/tmp/aegis_runs") if os.environ.get("VERCEL") else ROOT_DIR / "runs"
STATE_FILE = _WRITABLE_RUNS / "next_day_team.json"
BUNDLED_STATE_FILE = ROOT_DIR / "runs" / "next_day_team.json"
EXPERIENCE_LIB_FILE = _WRITABLE_RUNS / "harness_experience_library.json"

# Liquid cross-sector NSE 50 / 500 leaders for reliable 2-year daily replay
LIQUID_NSE_BASKET = [
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS",
    "SBIN.NS", "LT.NS", "ITC.NS", "BHARTIARTL.NS", "KOTAKBANK.NS",
    "AXISBANK.NS", "HINDUNILVR.NS", "BAJFINANCE.NS", "MARUTI.NS", "SUNPHARMA.NS",
    "TITAN.NS", "ASIANPAINT.NS", "ULTRACEMCO.NS", "NTPC.NS", "POWERGRID.NS",
    "TATASTEEL.NS", "JSWSTEEL.NS", "M&M.NS", "HCLTECH.NS", "WIPRO.NS",
    "ADANIENT.NS", "ADANIPORTS.NS", "TECHM.NS", "TRENT.NS", "HAL.NS",
    "BAJAJFINSV.NS", "CIPLA.NS", "DRREDDY.NS", "COALINDIA.NS", "ONGC.NS",
    "EICHERMOT.NS", "APOLLOHOSP.NS", "NESTLEIND.NS", "INDUSINDBK.NS", "BPCL.NS",
]

FACTOR_NAMES = [
    "momentum_5d",
    "macd_slope",
    "volume_flow",
    "trend_align",
    "rsi_reversion",
    "rel_strength",
]


def _fetch_2y_bars(ticker: str) -> list[OHLCVBar]:
    encoded = urllib.parse.quote(ticker, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range=2y&interval=1d"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AegisQuant/1.0",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=12) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    result = payload.get("chart", {}).get("result")
    if not result:
        return []
    entry = result[0]
    ts = entry.get("timestamp") or []
    q = (entry.get("indicators", {}).get("quote") or [{}])[0]
    opens, highs, lows, closes, vols = (
        q.get("open") or [], q.get("high") or [], q.get("low") or [],
        q.get("close") or [], q.get("volume") or [],
    )
    bars: list[OHLCVBar] = []
    for i, t in enumerate(ts):
        c = closes[i] if i < len(closes) else None
        if c is None or c <= 0:
            continue
        dt = datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%d")
        bars.append(
            OHLCVBar(
                date=dt,
                open=float(opens[i] if i < len(opens) and opens[i] is not None else c),
                high=float(highs[i] if i < len(highs) and highs[i] is not None else c),
                low=float(lows[i] if i < len(lows) and lows[i] is not None else c),
                close=float(c),
                volume=float(vols[i] if i < len(vols) and vols[i] is not None else 0.0),
            )
        )
    bars.sort(key=lambda b: b.date)
    # Deduplicate by date keeping last
    dedup: dict[str, OHLCVBar] = {b.date: b for b in bars}
    return [dedup[d] for d in sorted(dedup)]


def _compute_feature_matrix(bars: list[OHLCVBar], nifty_ret_map: dict[str, float]) -> dict[str, dict[str, Any]]:
    """Precomputes fast, strictly point-in-time daily features per date for one ticker."""
    n = len(bars)
    if n < 60:
        return {}

    closes = [b.close for b in bars]
    vols = [b.volume for b in bars]

    # EMA12, EMA26, MACD, Signal
    def _ema(vals: list[float], p: int) -> list[float]:
        k = 2.0 / (p + 1)
        out = [vals[0]]
        for v in vals[1:]:
            out.append(v * k + out[-1] * (1.0 - k))
        return out

    ema12 = _ema(closes, 12)
    ema26 = _ema(closes, 26)
    macd = [a - b for a, b in zip(ema12, ema26)]
    sig = _ema(macd, 9)

    # Wilder RSI(14)
    rsi_arr = [50.0] * n
    gains = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, n)]
    losses = [max(0.0, closes[i - 1] - closes[i]) for i in range(1, n)]
    if len(gains) >= 14:
        ag = sum(gains[:14]) / 14.0
        al = sum(losses[:14]) / 14.0
        rsi_arr[14] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
        for i in range(14, len(gains)):
            ag = (ag * 13.0 + gains[i]) / 14.0
            al = (al * 13.0 + losses[i]) / 14.0
            rsi_arr[i + 1] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)

    feats: dict[str, dict[str, Any]] = {}
    for i in range(50, n):
        b = bars[i]
        c = closes[i]
        prev = closes[i - 1]
        r1 = (c - prev) / prev if prev > 0 else 0.0
        r5 = (c - closes[i - 5]) / closes[i - 5] if closes[i - 5] > 0 else 0.0
        sma20 = sum(closes[i - 19 : i + 1]) / 20.0
        sma50 = sum(closes[i - 49 : i + 1]) / 50.0
        avg_v20 = sum(vols[i - 19 : i + 1]) / 20.0
        vol_ratio = (vols[i] / avg_v20) if avg_v20 > 0 else 1.0

        # Realized 20d volatility
        rets = [(closes[k] - closes[k - 1]) / closes[k - 1] for k in range(i - 19, i + 1) if closes[k - 1] > 0]
        mean_r = sum(rets) / len(rets) if rets else 0.0
        ann_vol = math.sqrt(sum((x - mean_r) ** 2 for x in rets) / max(1, len(rets) - 1)) * math.sqrt(252.0)

        # Normalized factor signals (-1 to +1)
        f_mom = max(-1.0, min(1.0, r5 * 18.0))
        macd_hist = macd[i] - sig[i]
        macd_prev = macd[i - 1] - sig[i - 1]
        f_macd = max(-1.0, min(1.0, ((macd_hist - macd_prev) / max(1e-6, c)) * 450.0 + (0.3 if macd_hist > 0 else -0.3)))

        # Intraday close location * volume surge
        rng = max(1e-6, b.high - b.low)
        close_loc = ((c - b.low) / rng) * 2.0 - 1.0  # -1 low close, +1 high close
        f_vol = max(-1.0, min(1.0, close_loc * min(1.8, vol_ratio)))

        f_trend = (0.5 if c > sma20 else -0.5) + (0.5 if sma20 > sma50 else -0.5)
        # RSI mean reversion signal (buy dip when oversold, fade overbought)
        rsi = rsi_arr[i]
        f_rsi_rev = max(-1.0, min(1.0, (50.0 - rsi) / 28.0))

        # Relative strength vs NIFTY 50 same day
        n_ret = nifty_ret_map.get(b.date, 0.0)
        f_rs = max(-1.0, min(1.0, (r1 - n_ret) * 30.0))

        feats[b.date] = {
            "date": b.date,
            "close": round(c, 2),
            "r1_pct": round(r1 * 100.0, 2),
            "r5_pct": round(r5 * 100.0, 2),
            "rsi": round(rsi, 1),
            "ann_vol": round(ann_vol, 4),
            "vol_ratio": round(vol_ratio, 2),
            "sma20": round(sma20, 2),
            "sma50": round(sma50, 2),
            "macd_state": "bullish" if macd_hist >= 0 else "bearish",
            "signals": {
                "momentum_5d": round(f_mom, 3),
                "macd_slope": round(f_macd, 3),
                "volume_flow": round(f_vol, 3),
                "trend_align": round(f_trend, 3),
                "rsi_reversion": round(f_rsi_rev, 3),
                "rel_strength": round(f_rs, 3),
            },
        }
    return feats


def _diagnose_fault(feat: dict[str, Any], side: str, actual_pct: float) -> tuple[str, str]:
    """Post-Mortem Fault-Finder Agent diagnosing WHY a next-day pick went wrong."""
    rsi = feat["rsi"]
    vol = feat["ann_vol"]
    vr = feat["vol_ratio"]
    trend = feat["signals"]["trend_align"]

    if side == "BUY" and rsi >= 66:
        return "OVERBOUGHT_PULLBACK", f"RSI was stretched ({rsi:.1f}); profit-taking hit next day ({actual_pct:+.2f}%)."
    if side == "SELL" and rsi <= 34:
        return "OVERSOLD_BOUNCE", f"RSI was oversold ({rsi:.1f}); dip-buyers bounced it ({actual_pct:+.2f}%)."
    if vol > 0.30:
        return "VOLATILITY_WHIPSAW", f"High annualized volatility ({vol*100:.1f}%) caused a noisy reversal ({actual_pct:+.2f}%)."
    if vr < 0.75:
        return "LOW_VOLUME_FAKEOUT", f"Weak volume confirmation ({vr:.2f}x avg) failed to follow through."
    if (side == "BUY" and trend < 0) or (side == "SELL" and trend > 0):
        return "TREND_FIGHT", f"Picked against dominant SMA 20/50 trend ({actual_pct:+.2f}%)."
    return "OVERNIGHT_NEWS_SHOCK", f"Technicals aligned but market/overnight flow reversed ({actual_pct:+.2f}%)."


def _score_news_sentiment(articles: list[dict[str, str]]) -> tuple[float, str]:
    pos_kw = ("gain", "rally", "surge", "record", "high", "buy", "upgrade", "profit", "win", "order", "growth", "bull")
    neg_kw = ("fall", "drop", "slump", "loss", "sell", "downgrade", "cut", "probe", "fine", "warn", "bear", "crash", "miss")
    score = 0
    for a in articles:
        low = a["title"].lower()
        score += sum(1 for k in pos_kw if k in low)
        score -= sum(1 for k in neg_kw if k in low)
    if score > 0:
        return min(1.0, score * 0.2), "POSITIVE"
    if score < 0:
        return max(-1.0, score * 0.2), "NEGATIVE"
    return 0.0, "NEUTRAL"


def run_two_year_self_learning_replay(
    start_date: str = "2025-01-01",
    cost_bps: float = 10.0,
    basket: list[str] | None = None,
) -> dict[str, Any]:
    """Downloads 2 years of real NSE data, replays EVERY day from 2025 -> now picking
    Top 5 BUY + Top 5 SELL for tomorrow, grades actual next-day points & %, diagnoses
    faults on misses, and updates adaptive factor weights online for the next day.
    """
    targets = basket or LIQUID_NSE_BASKET
    cost_pct = cost_bps / 100.0  # 10 bps = 0.10%

    # Load NIFTY 50 daily returns for relative strength
    nifty_bars = load_nifty_all_bars()
    nifty_ret_map: dict[str, float] = {}
    for i in range(1, len(nifty_bars)):
        prev = nifty_bars[i - 1].close
        nifty_ret_map[nifty_bars[i].date] = (nifty_bars[i].close - prev) / prev if prev > 0 else 0.0

    # Parallel download of real 2Y OHLCV from Yahoo Finance
    raw_map: dict[str, list[OHLCVBar]] = {}
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        fmap = {pool.submit(_fetch_2y_bars, sym): sym for sym in targets}
        for fut in as_completed(fmap):
            sym = fmap[fut]
            try:
                bars = fut.result()
                if len(bars) >= 80:
                    raw_map[sym] = bars
            except Exception as exc:
                errors.append(f"{sym}: {exc}")

    # Compute point-in-time feature matrix
    feat_map: dict[str, dict[str, dict[str, Any]]] = {
        sym: _compute_feature_matrix(bars, nifty_ret_map)
        for sym, bars in raw_map.items()
    }
    price_map: dict[str, dict[str, float]] = {
        sym: {b.date: b.close for b in bars}
        for sym, bars in raw_map.items()
    }

    all_dates = sorted({d for fm in feat_map.values() for d in fm.keys() if d >= start_date})
    if len(all_dates) < 10:
        raise ValueError(f"Insufficient aligned trading days since {start_date}: got {len(all_dates)}")

    # Equal starting weights for the 6 factors
    initial_weights = {f: 1.0 for f in FACTOR_NAMES}
    weights = dict(initial_weights)
    lr = 0.04  # Gentle online adaptation rate

    daily_logs: list[dict[str, Any]] = []
    fault_counts: dict[str, int] = {}
    all_hits = 0
    all_picks = 0
    buy_hits = 0
    buy_total = 0
    sell_hits = 0
    sell_total = 0
    total_net_sum = 0.0
    first_half_hits, first_half_tot = 0, 0
    second_half_hits, second_half_tot = 0, 0
    mid_idx = max(1, (len(all_dates) - 1) // 2)

    # ---- HARNESS² RECURSIVE PROPOSE → PROBE → COMPOSE ENGINE ----
    # Instead of blindly mutating weights every day (which overfits daily noise),
    # Harness² proposes candidate harness edits (weights + safety filters),
    # PROBES each strictly on the past rolling 25 trading days, and COMPOSES
    # only edits that beat the active harness — logging lessons to an Experience Library.
    active_harness = {
        "weights": dict(initial_weights),
        "max_rsi_buy": 100.0,
        "min_rsi_sell": 0.0,
        "max_vol_cap": 1.0,
        "min_vol_ratio": 0.0,
    }
    experience_library: list[dict[str, Any]] = []
    harness_accepted = 0
    harness_rejected = 0
    eval_dates = all_dates[:-1]

    def _eval_harness_on_window(h: dict[str, Any], window_indices: list[int]) -> tuple[float, float]:
        hits, tot, net_sum = 0, 0, 0.0
        hw = h["weights"]
        for wi in window_indices:
            dt = all_dates[wi]
            dn = all_dates[wi + 1]
            sc = []
            for sym, fm in feat_map.items():
                ft = fm.get(dt)
                nc = price_map[sym].get(dn)
                if not ft or nc is None:
                    continue
                if ft["ann_vol"] > h["max_vol_cap"] or ft["vol_ratio"] < h["min_vol_ratio"]:
                    continue
                val = sum(hw[f] * ft["signals"][f] for f in FACTOR_NAMES)
                sc.append((sym, val, ft, nc))
            if len(sc) < 10:
                continue
            sc.sort(key=lambda x: x[1], reverse=True)
            buys = [x for x in sc if x[2]["rsi"] <= h["max_rsi_buy"]][:5]
            sells = [x for x in reversed(sc) if x[2]["rsi"] >= h["min_rsi_sell"]][:5]
            for side, grp in (("BUY", buys), ("SELL", sells)):
                for sym, val, ft, nc in grp:
                    act = ((nc - ft["close"]) / ft["close"]) * 100.0
                    d_pct = act if side == "BUY" else -act
                    tot += 1
                    net_sum += d_pct - cost_pct
                    if d_pct > 0:
                        hits += 1
        if tot == 0:
            return 0.0, -99.0
        return (hits / tot) * 100.0, net_sum / tot

    # Walk-forward day-by-day replay (day t predicts day t+1!)
    for idx in range(len(eval_dates)):
        d_today = all_dates[idx]
        d_next = all_dates[idx + 1]

        # Every 20 trading days (after 30-day warmup), run Harness² Propose → Probe → Compose
        if idx >= 30 and idx % 20 == 0:
            probe_window = list(range(idx - 25, idx))
            base_wr, base_net = _eval_harness_on_window(active_harness, probe_window)
            # Dominant fault in last 20 days drives proposals
            recent_faults: dict[str, int] = {}
            for log in daily_logs[-20:]:
                for pk in log["picks"]:
                    if pk["fault"] != "NONE":
                        recent_faults[pk["fault"]] = recent_faults.get(pk["fault"], 0) + 1
            dom_fault = max(recent_faults, key=recent_faults.get) if recent_faults else "NONE"

            proposals: list[tuple[str, dict[str, Any]]] = []
            # Proposal 1: Boost RSI reversion (mean-reversion regime)
            p1 = {**active_harness, "weights": {**active_harness["weights"], "rsi_reversion": min(2.2, active_harness["weights"]["rsi_reversion"] * 1.25), "momentum_5d": max(0.3, active_harness["weights"]["momentum_5d"] * 0.85)}}
            proposals.append(("Boost RSI mean-reversion vs momentum", p1))
            # Proposal 2: Boost MACD + Trend (trend-following regime)
            p2 = {**active_harness, "weights": {**active_harness["weights"], "macd_slope": min(2.2, active_harness["weights"]["macd_slope"] * 1.25), "trend_align": min(2.2, active_harness["weights"]["trend_align"] * 1.20)}}
            proposals.append(("Boost MACD & SMA trend alignment", p2))
            # Proposal 3: Fault-targeted RSI guardrails
            if dom_fault in ("OVERBOUGHT_PULLBACK", "OVERSOLD_BOUNCE"):
                p3 = {**active_harness, "max_rsi_buy": 68.0, "min_rsi_sell": 32.0}
                proposals.append((f"Guardrail against {dom_fault} (RSI 32–68)", p3))
            # Proposal 4: Fault-targeted Volatility / Volume filter
            p4 = {**active_harness, "max_vol_cap": 0.32, "min_vol_ratio": 0.70}
            proposals.append(("Filter extreme vol (>32%) & low vol (<0.7x)", p4))

            best_name, best_cand, best_wr, best_net = "KEEP_ACTIVE", active_harness, base_wr, base_net
            for pname, cand in proposals:
                c_wr, c_net = _eval_harness_on_window(cand, probe_window)
                # Strict improvement gate: better net avg AND at least equal/higher win rate
                if (c_net > best_net + 0.02) and (c_wr >= base_wr):
                    best_name, best_cand, best_wr, best_net = pname, cand, c_wr, c_net

            accepted = best_name != "KEEP_ACTIVE"
            if accepted:
                active_harness = best_cand
                weights = dict(active_harness["weights"])
                harness_accepted += 1
            else:
                harness_rejected += 1

            experience_library.append({
                "date": d_today,
                "dominant_fault": dom_fault,
                "proposal": best_name,
                "status": "COMPOSED" if accepted else "REJECTED",
                "base_probe_wr": round(base_wr, 1),
                "new_probe_wr": round(best_wr, 1),
                "delta_net_pct": round(best_net - base_net, 3),
            })

        scored = []
        hw = active_harness["weights"]
        for sym, fm in feat_map.items():
            ft = fm.get(d_today)
            next_close = price_map[sym].get(d_next)
            if not ft or next_close is None:
                continue
            if ft["ann_vol"] > active_harness["max_vol_cap"] or ft["vol_ratio"] < active_harness["min_vol_ratio"]:
                continue
            score = sum(hw[f] * ft["signals"][f] for f in FACTOR_NAMES)
            scored.append((sym, score, ft, next_close))

        if len(scored) < 10:
            continue

        scored.sort(key=lambda x: x[1], reverse=True)
        top_buys = [x for x in scored if x[2]["rsi"] <= active_harness["max_rsi_buy"]][:5]
        top_sells = [x for x in reversed(scored) if x[2]["rsi"] >= active_harness["min_rsi_sell"]][:5]

        day_picks = []
        day_hits = 0
        day_net_sum = 0.0
        day_faults: list[str] = []

        for side, group in (("BUY", top_buys), ("SELL", top_sells)):
            for sym, score, ft, next_close in group:
                entry = ft["close"]
                pts = round(next_close - entry, 2)
                actual_pct = ((next_close - entry) / entry) * 100.0 if entry > 0 else 0.0
                dir_pct = actual_pct if side == "BUY" else -actual_pct
                net_pct = dir_pct - cost_pct
                hit = dir_pct > 0.0

                all_picks += 1
                total_net_sum += net_pct
                if hit:
                    all_hits += 1
                    day_hits += 1
                if side == "BUY":
                    buy_total += 1
                    if hit:
                        buy_hits += 1
                else:
                    sell_total += 1
                    if hit:
                        sell_hits += 1

                if idx < mid_idx:
                    first_half_tot += 1
                    if hit:
                        first_half_hits += 1
                else:
                    second_half_tot += 1
                    if hit:
                        second_half_hits += 1

                fault_code, fault_reason = ("NONE", "Direction matched prediction.")
                if not hit:
                    fault_code, fault_reason = _diagnose_fault(ft, side, actual_pct)
                    fault_counts[fault_code] = fault_counts.get(fault_code, 0) + 1
                    day_faults.append(f"{sym.replace('.NS','')}: {fault_code}")

                day_net_sum += net_pct
                day_picks.append(
                    {
                        "ticker": sym,
                        "side": side,
                        "score": round(score, 2),
                        "entry": entry,
                        "next_close": round(next_close, 2),
                        "points": pts,
                        "actual_pct": round(actual_pct, 2),
                        "net_pct": round(net_pct, 2),
                        "hit": hit,
                        "fault": fault_code,
                        "lesson": fault_reason,
                    }
                )

        # Normalize displayed weights
        w_mean = sum(weights.values()) / len(weights)
        if w_mean > 0:
            weights = {f: round(weights[f] / w_mean, 3) for f in FACTOR_NAMES}

        daily_logs.append(
            {
                "signal_date": d_today,
                "result_date": d_next,
                "hits": day_hits,
                "total": len(day_picks),
                "hit_rate_pct": round((day_hits / max(1, len(day_picks))) * 100.0, 1),
                "avg_net_pct": round(day_net_sum / max(1, len(day_picks)), 2),
                "top_fault": day_faults[0] if day_faults else "All picks right!",
                "picks": day_picks,
            }
        )

    # Generate LIVE Tomorrow's Top 5 BUY & Top 5 SELL using the latest day + LEARNED weights!
    latest_date = all_dates[-1]
    live_scored = []
    for sym, fm in feat_map.items():
        ft = fm.get(latest_date)
        if not ft:
            continue
        score = sum(weights[f] * ft["signals"][f] for f in FACTOR_NAMES)
        live_scored.append((sym, score, ft))

    live_scored.sort(key=lambda x: x[1], reverse=True)
    raw_buy = live_scored[:5]
    raw_sell = list(reversed(live_scored[-5:]))

    def _enrich_live(sym: str, score: float, ft: dict[str, Any], side: str) -> dict[str, Any]:
        sec = get_security_master(sym)
        news = fetch_live_nse_news(sym, limit=2)
        ns_score, ns_label = _score_news_sentiment(news["articles"])
        headline = news["articles"][0]["title"] if news["articles"] else "No breaking headline found."
        publisher = news["articles"][0]["publisher"] if news["articles"] else "RSS"
        # Expected 1-day range from realized volatility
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
            "confidence_pct": min(82, max(51, int(52 + abs(score) * 7.5))),
            "est_move_pts": est_pts,
            "est_move_pct": round((est_pts / ft["close"]) * 100.0, 2) if ft["close"] else 0.0,
            "rsi": ft["rsi"],
            "vol_ratio": ft["vol_ratio"],
            "macd": ft["macd_state"],
            "news_sentiment": ns_label,
            "news_headline": headline,
            "news_publisher": publisher,
        }

    with ThreadPoolExecutor(max_workers=10) as pool:
        buy_futs = [pool.submit(_enrich_live, s, sc, ft, "BUY") for s, sc, ft in raw_buy]
        sell_futs = [pool.submit(_enrich_live, s, sc, ft, "SELL") for s, sc, ft in raw_sell]
        tomorrow_buys = [f.result() for f in buy_futs]
        tomorrow_sells = [f.result() for f in sell_futs]

    # Sort tomorrow picks cleanly
    tomorrow_buys.sort(key=lambda x: x["score"], reverse=True)
    tomorrow_sells.sort(key=lambda x: x["score"])

    # Recent fault ranking
    fault_breakdown = [
        {"fault": k, "count": v, "pct": round((v / max(1, all_picks - all_hits)) * 100.0, 1)}
        for k, v in sorted(fault_counts.items(), key=lambda kv: kv[1], reverse=True)
    ]

    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "replay_period": f"{all_dates[0]} → {all_dates[-1]}",
        "trading_days": len(daily_logs),
        "tickers_tested": len(feat_map),
        "latest_signal_date": latest_date,
        "cost_bps": cost_bps,
        "disclaimer": (
            "No AI can guarantee tomorrow's stock moves. These are probabilistic high-conviction picks "
            "using learned weights from real 2025–2026 daily walk-forward replays plus live news — "
            "for research & paper testing only."
        ),
        "summary": {
            "total_picks": all_picks,
            "win_rate_pct": round((all_hits / max(1, all_picks)) * 100.0, 1),
            "buy_win_rate_pct": round((buy_hits / max(1, buy_total)) * 100.0, 1),
            "sell_win_rate_pct": round((sell_hits / max(1, sell_total)) * 100.0, 1),
            "avg_net_1d_pct": round(total_net_sum / max(1, all_picks), 3),
            "first_half_win_pct": round((first_half_hits / max(1, first_half_tot)) * 100.0, 1),
            "second_half_win_pct": round((second_half_hits / max(1, second_half_tot)) * 100.0, 1),
        },
        "weights": {
            "initial": initial_weights,
            "learned": weights,
        },
        "harness2": {
            "source_repo": "https://github.com/google-research/harness2",
            "mode": "Propose → Probe → Compose + Experience Library",
            "cycles_run": len(experience_library),
            "edits_composed": harness_accepted,
            "edits_rejected": harness_rejected,
            "active_guardrails": {
                "max_rsi_buy": active_harness["max_rsi_buy"],
                "min_rsi_sell": active_harness["min_rsi_sell"],
                "max_vol_cap": active_harness["max_vol_cap"],
                "min_vol_ratio": active_harness["min_vol_ratio"],
            },
            "experience_library": list(reversed(experience_library)),
        },
        "fault_breakdown": fault_breakdown,
        "tomorrow_picks": {
            "buy": tomorrow_buys,
            "sell": tomorrow_sells,
        },
        "recent_days": list(reversed(daily_logs[-30:])),
        "errors": errors[:10],
    }

    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(result, indent=2), encoding="utf-8")
    EXPERIENCE_LIB_FILE.write_text(json.dumps(result["harness2"], indent=2), encoding="utf-8")
    return result


def load_next_day_team() -> dict[str, Any]:
    for fp in (STATE_FILE, BUNDLED_STATE_FILE):
        if fp.exists():
            return json.loads(fp.read_text(encoding="utf-8"))
    return run_two_year_self_learning_replay()


if __name__ == "__main__":
    out = run_two_year_self_learning_replay()
    s = out["summary"]
    print(f"Replay: {out['replay_period']} | {out['trading_days']} days | {out['tickers_tested']} tickers")
    print(f"OVERALL: {s['total_picks']} picks | Win Rate: {s['win_rate_pct']}% | BUY: {s['buy_win_rate_pct']}% | SELL: {s['sell_win_rate_pct']}% | Avg Net 1D: {s['avg_net_1d_pct']:+.3f}%")
    print(f"LEARNING CHECK: First Half {s['first_half_win_pct']}% -> Second Half {s['second_half_win_pct']}%")
    print("LEARNED WEIGHTS:", out["weights"]["learned"])
    print("\nTOMORROW TOP 5 BUY:")
    for p in out["tomorrow_picks"]["buy"]:
        print(f"  {p['ticker']:14s} ₹{p['price']:8,.2f} | est {p['est_move_pts']:+7.2f} pts ({p['est_move_pct']:+.2f}%) | News: {p['news_sentiment']}")
    print("\nTOMORROW TOP 5 SELL:")
    for p in out["tomorrow_picks"]["sell"]:
        print(f"  {p['ticker']:14s} ₹{p['price']:8,.2f} | est {p['est_move_pts']:+7.2f} pts ({p['est_move_pct']:+.2f}%) | News: {p['news_sentiment']}")
