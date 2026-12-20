from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import csv
import json
import math
import time

from src.data.live_news import fetch_live_nse_news
from src.data.market_data import OHLCVBar, get_security_master, load_nifty_all_bars
from src.teams.next_day_team import (
    EXPERIENCE_LIB_FILE,
    FACTOR_NAMES,
    LIQUID_NSE_BASKET,
    STATE_FILE,
    _compute_feature_matrix,
    _diagnose_fault,
    _fetch_2y_bars,
    _score_news_sentiment,
)


ROOT_DIR = Path(__file__).resolve().parents[2]
HF_CSV_PATH = ROOT_DIR / "data" / "nifty500_5yr_data.csv"


def load_hf_nifty500_bars(csv_path: Path = HF_CSV_PATH) -> tuple[dict[str, list[OHLCVBar]], int, str, str]:
    """Reads IITKGP/Nifty500_companies_5_years_data CSV (552k rows, 500 stocks, 2021-2026)."""
    if not csv_path.exists():
        raise FileNotFoundError(f"Missing Hugging Face CSV: {csv_path}")

    by_ticker: dict[str, list[OHLCVBar]] = {}
    row_count = 0
    min_date = "9999-99-99"
    max_date = "0000-00-00"

    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            dt = (row.get("Date") or "").strip()[:10]
            sym = (row.get("Ticker") or "").strip().upper()
            if not dt or not sym:
                continue
            try:
                c = float(row.get("Close") or 0)
                if c <= 0:
                    continue
                o = float(row.get("Open") or c)
                h = float(row.get("High") or c)
                l = float(row.get("Low") or c)
                v = float(row.get("Volume") or 0)
            except (TypeError, ValueError):
                continue
            row_count += 1
            if dt < min_date:
                min_date = dt
            if dt > max_date:
                max_date = dt
            key = sym if sym.endswith(".NS") else f"{sym}.NS"
            by_ticker.setdefault(key, []).append(OHLCVBar(date=dt, open=o, high=h, low=l, close=c, volume=v))

    for sym, bars in by_ticker.items():
        bars.sort(key=lambda b: b.date)
    return by_ticker, row_count, min_date, max_date


def _build_equal_weight_market_ret(by_ticker: dict[str, list[OHLCVBar]]) -> dict[str, float]:
    """Computes equal-weight NIFTY 500 daily return per date for true relative strength."""
    sums: dict[str, list[float]] = {}
    for bars in by_ticker.values():
        for i in range(1, len(bars)):
            prev = bars[i - 1].close
            if prev > 0:
                r = (bars[i].close - prev) / prev
                if -0.25 < r < 0.25:  # Exclude unadjusted split artifacts
                    d = bars[i].date
                    acc = sums.get(d)
                    if acc is None:
                        sums[d] = [r, 1.0]
                    else:
                        acc[0] += r
                        acc[1] += 1.0
    return {d: v[0] / v[1] for d, v in sums.items() if v[1] > 0}


def run_5y_nifty500_harness_training(cost_bps: float = 10.0) -> dict[str, Any]:
    """Trains Next-Day Top 5 Team with Harness² Propose→Probe→Compose across all 500 stocks × 5 years."""
    t0 = time.time()
    print(f"Loading {HF_CSV_PATH}...")
    by_ticker, total_rows, min_date, max_date = load_hf_nifty500_bars()
    print(f"Loaded {total_rows:,} rows | {len(by_ticker)} tickers | {min_date} → {max_date}")

    mkt_ret_map = _build_equal_weight_market_ret(by_ticker)

    # Precompute daily feature matrix across ALL 500 stocks
    feat_by_date: dict[str, list[tuple[str, dict[str, Any], float]]] = {}
    # Store aligned features per ticker to compute next-day closes cleanly
    tickers_used = 0
    for sym, bars in by_ticker.items():
        if len(bars) < 80:
            continue
        # Only skip obvious broken/flat tickers
        fm = _compute_feature_matrix(bars, mkt_ret_map)
        if not fm:
            continue
        tickers_used += 1
        close_map = {b.date: b.close for b in bars}
        dates_sorted = sorted(fm.keys())
        for i in range(len(dates_sorted) - 1):
            dt = dates_sorted[i]
            dn = dates_sorted[i + 1]
            ft = fm[dt]
            nc = close_map.get(dn)
            if nc is None or nc <= 0:
                continue
            # Guard against split jumps > 22% overnight distorting learning
            raw_r = (nc - ft["close"]) / ft["close"]
            if abs(raw_r) > 0.22:
                continue
            feat_by_date.setdefault(dt, []).append((sym, ft, nc))

    all_dates = sorted(feat_by_date.keys())
    print(f"Precomputed features for {tickers_used} stocks across {len(all_dates)} trading days ({time.time() - t0:.1f}s)")

    cost_pct = cost_bps / 100.0
    initial_weights = {f: 1.0 for f in FACTOR_NAMES}
    active_harness = {
        "weights": dict(initial_weights),
        "max_rsi_buy": 100.0,
        "min_rsi_sell": 0.0,
        "max_vol_cap": 0.55,
        "min_vol_ratio": 0.4,
    }
    experience_library: list[dict[str, Any]] = []
    harness_accepted = 0
    harness_rejected = 0

    def _eval_window(h: dict[str, Any], window_dates: list[str]) -> tuple[float, float]:
        hits, tot, net_sum = 0, 0, 0.0
        hw = h["weights"]
        for dt in window_dates:
            entries = feat_by_date.get(dt) or []
            sc = []
            for sym, ft, nc in entries:
                if ft["ann_vol"] > h["max_vol_cap"] or ft["vol_ratio"] < h["min_vol_ratio"]:
                    continue
                val = sum(hw[f] * ft["signals"][f] for f in FACTOR_NAMES)
                sc.append((sym, val, ft, nc))
            if len(sc) < 20:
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

    # Track 5-year walk-forward stats (training phase 2021-2024 vs OOS test 2025-2026)
    daily_logs: list[dict[str, Any]] = []
    fault_counts: dict[str, int] = {}
    all_hits = all_picks = 0
    buy_hits = buy_tot = 0
    sell_hits = sell_tot = 0
    train_hits = train_tot = 0
    test_hits = test_tot = 0
    total_net_sum = 0.0
    test_net_sum = 0.0
    test_days = 0
    split_date = "2025-01-01"

    for idx, d_today in enumerate(all_dates):
        # Every 30 trading days run Harness² Propose → Probe → Compose on rolling past 40 days
        if idx >= 45 and idx % 30 == 0:
            probe_dates = all_dates[idx - 40 : idx]
            base_wr, base_net = _eval_window(active_harness, probe_dates)

            recent_faults: dict[str, int] = {}
            for log in daily_logs[-20:]:
                for pk in log["picks"]:
                    if pk["fault"] != "NONE":
                        recent_faults[pk["fault"]] = recent_faults.get(pk["fault"], 0) + 1
            dom_fault = max(recent_faults, key=recent_faults.get) if recent_faults else "NONE"

            w = active_harness["weights"]
            proposals: list[tuple[str, dict[str, Any]]] = [
                ("Boost MACD & SMA trend weights", {**active_harness, "weights": {**w, "macd_slope": min(2.4, w["macd_slope"] * 1.25), "trend_align": min(2.4, w["trend_align"] * 1.20)}}),
                ("Boost RSI mean-reversion vs 5D momentum", {**active_harness, "weights": {**w, "rsi_reversion": min(2.4, w["rsi_reversion"] * 1.25), "momentum_5d": max(0.2, w["momentum_5d"] * 0.80)}}),
                ("Boost volume flow & relative strength", {**active_harness, "weights": {**w, "volume_flow": min(2.4, w["volume_flow"] * 1.25), "rel_strength": min(2.4, w["rel_strength"] * 1.20)}}),
                ("Add RSI 32–68 anti-chasing guardrail", {**active_harness, "max_rsi_buy": 68.0, "min_rsi_sell": 32.0}),
                ("Tighten volatility cap (<35%) & volume (>0.8x)", {**active_harness, "max_vol_cap": 0.35, "min_vol_ratio": 0.80}),
            ]

            best_name, best_cand, best_wr, best_net = "KEEP_ACTIVE", active_harness, base_wr, base_net
            for pname, cand in proposals:
                c_wr, c_net = _eval_window(cand, probe_dates)
                if (c_net > best_net + 0.03) and (c_wr >= base_wr):
                    best_name, best_cand, best_wr, best_net = pname, cand, c_wr, c_net

            accepted = best_name != "KEEP_ACTIVE"
            if accepted:
                active_harness = best_cand
                harness_accepted += 1
            else:
                harness_rejected += 1

            experience_library.append(
                {
                    "date": d_today,
                    "dominant_fault": dom_fault,
                    "proposal": best_name,
                    "status": "COMPOSED" if accepted else "REJECTED",
                    "base_probe_wr": round(base_wr, 1),
                    "new_probe_wr": round(best_wr, 1),
                    "delta_net_pct": round(best_net - base_net, 3),
                }
            )

        entries = feat_by_date[d_today]
        hw = active_harness["weights"]
        sc = []
        for sym, ft, nc in entries:
            if ft["ann_vol"] > active_harness["max_vol_cap"] or ft["vol_ratio"] < active_harness["min_vol_ratio"]:
                continue
            val = sum(hw[f] * ft["signals"][f] for f in FACTOR_NAMES)
            sc.append((sym, val, ft, nc))

        if len(sc) < 20:
            continue

        sc.sort(key=lambda x: x[1], reverse=True)
        buys = [x for x in sc if x[2]["rsi"] <= active_harness["max_rsi_buy"]][:5]
        sells = [x for x in reversed(sc) if x[2]["rsi"] >= active_harness["min_rsi_sell"]][:5]

        day_picks = []
        day_hits = 0
        day_net_sum = 0.0
        day_faults: list[str] = []
        d_next = all_dates[idx + 1] if idx + 1 < len(all_dates) else d_today
        is_test = d_today >= split_date
        if is_test:
            test_days += 1

        for side, grp in (("BUY", buys), ("SELL", sells)):
            for sym, val, ft, nc in grp:
                entry = ft["close"]
                pts = round(nc - entry, 2)
                actual_pct = ((nc - entry) / entry) * 100.0
                dir_pct = actual_pct if side == "BUY" else -actual_pct
                net_pct = dir_pct - cost_pct
                hit = dir_pct > 0.0

                all_picks += 1
                total_net_sum += net_pct
                if hit:
                    all_hits += 1
                    day_hits += 1
                if side == "BUY":
                    buy_tot += 1
                    if hit:
                        buy_hits += 1
                else:
                    sell_tot += 1
                    if hit:
                        sell_hits += 1
                if is_test:
                    test_tot += 1
                    test_net_sum += net_pct
                    if hit:
                        test_hits += 1
                else:
                    train_tot += 1
                    if hit:
                        train_hits += 1

                fault_code, fault_reason = ("NONE", "Direction matched prediction.")
                if not hit:
                    fault_code, fault_reason = _diagnose_fault(ft, side, actual_pct)
                    fault_counts[fault_code] = fault_counts.get(fault_code, 0) + 1
                    day_faults.append(f"{sym.replace('.NS', '')}: {fault_code}")

                day_net_sum += net_pct
                day_picks.append(
                    {
                        "ticker": sym,
                        "side": side,
                        "score": round(val, 2),
                        "entry": entry,
                        "next_close": round(nc, 2),
                        "points": pts,
                        "actual_pct": round(actual_pct, 2),
                        "net_pct": round(net_pct, 2),
                        "hit": hit,
                        "fault": fault_code,
                        "lesson": fault_reason,
                    }
                )

        if d_today >= "2026-04-01":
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
        elif len(daily_logs) < 25 and idx % 50 == 0:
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

    # Normalize learned weights for clean display (mean = 1.0)
    raw_w = active_harness["weights"]
    w_mean = sum(raw_w.values()) / len(raw_w)
    norm_weights = {f: round(raw_w[f] / w_mean, 3) for f in FACTOR_NAMES}

    # Generate LIVE Tomorrow's Top 5 BUY & SELL using the 5-Year/500-Stock TRAINED weights + live Yahoo + live News!
    nifty_bars = load_nifty_all_bars()
    n_ret = {
        nifty_bars[i].date: (nifty_bars[i].close - nifty_bars[i - 1].close) / nifty_bars[i - 1].close
        for i in range(1, len(nifty_bars))
        if nifty_bars[i - 1].close > 0
    }
    live_scored = []
    latest_live_date = max_date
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
                if d_last > latest_live_date:
                    latest_live_date = d_last
                if ft["ann_vol"] > active_harness["max_vol_cap"] or ft["vol_ratio"] < active_harness["min_vol_ratio"]:
                    continue
                score = sum(raw_w[f] * ft["signals"][f] for f in FACTOR_NAMES)
                live_scored.append((sym, score, ft))
            except Exception:
                continue

    live_scored.sort(key=lambda x: x[1], reverse=True)
    raw_buy = [x for x in live_scored if x[2]["rsi"] <= active_harness["max_rsi_buy"]][:5]
    raw_sell = [x for x in reversed(live_scored) if x[2]["rsi"] >= active_harness["min_rsi_sell"]][:5]

    def _enrich_live(sym: str, score: float, ft: dict[str, Any], side: str) -> dict[str, Any]:
        sec = get_security_master(sym)
        news = fetch_live_nse_news(sym, limit=2)
        _, ns_label = _score_news_sentiment(news["articles"])
        headline = news["articles"][0]["title"] if news["articles"] else "No breaking headline found."
        publisher = news["articles"][0]["publisher"] if news["articles"] else "RSS"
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
            "confidence_pct": min(84, max(51, int(52 + abs(score) * 7.0))),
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
        tomorrow_buys = sorted([f.result() for f in buy_futs], key=lambda x: x["score"], reverse=True)
        tomorrow_sells = sorted([f.result() for f in sell_futs], key=lambda x: x["score"])

    fault_breakdown = [
        {"fault": k, "count": v, "pct": round((v / max(1, all_picks - all_hits)) * 100.0, 1)}
        for k, v in sorted(fault_counts.items(), key=lambda kv: kv[1], reverse=True)
    ]

    elapsed = round(time.time() - t0, 1)
    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_source": "IITKGP/Nifty500_companies_5_years_data (Hugging Face)",
        "total_rows_trained": total_rows,
        "training_seconds": elapsed,
        "replay_period": f"{all_dates[0]} → {all_dates[-1]} (5Y × {tickers_used} NIFTY 500)",
        "trading_days": len(all_dates),
        "test_days_2025_2026": test_days,
        "tickers_tested": tickers_used,
        "latest_signal_date": latest_live_date,
        "cost_bps": cost_bps,
        "disclaimer": (
            "Trained on 552k real rows (IITKGP NIFTY 500 5-Year dataset, 2021–2026) + Harness² "
            "Propose→Probe→Compose. No AI can guarantee tomorrow's stock moves — research & paper mode only."
        ),
        "summary": {
            "total_picks": all_picks,
            "win_rate_pct": round((all_hits / max(1, all_picks)) * 100.0, 1),
            "buy_win_rate_pct": round((buy_hits / max(1, buy_tot)) * 100.0, 1),
            "sell_win_rate_pct": round((sell_hits / max(1, sell_tot)) * 100.0, 1),
            "avg_net_1d_pct": round(total_net_sum / max(1, all_picks), 3),
            "first_half_win_pct": round((train_hits / max(1, train_tot)) * 100.0, 1),
            "second_half_win_pct": round((test_hits / max(1, test_tot)) * 100.0, 1),
            "test_avg_net_1d_pct": round(test_net_sum / max(1, test_tot), 3),
        },
        "weights": {
            "initial": initial_weights,
            "learned": norm_weights,
        },
        "harness2": {
            "source_repo": "https://github.com/google-research/harness2",
            "mode": "5-Year / 500-Stock Propose → Probe → Compose + Experience Library",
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
        "recent_days": list(reversed(daily_logs[-35:])),
        "errors": [],
    }

    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(result, indent=2), encoding="utf-8")
    EXPERIENCE_LIB_FILE.write_text(json.dumps(result["harness2"], indent=2), encoding="utf-8")
    print(
        f"\nDONE in {elapsed}s | {total_rows:,} rows | {all_picks:,} picks | "
        f"5Y WR: {result['summary']['win_rate_pct']}% | "
        f"2021–24 Train: {result['summary']['first_half_win_pct']}% → "
        f"2025–26 Test: {result['summary']['second_half_win_pct']}% | "
        f"Harness² Composed: {harness_accepted}/{len(experience_library)}"
    )
    print("LEARNED WEIGHTS:", norm_weights)
    print("GUARDRAILS:", result["harness2"]["active_guardrails"])
    return result


if __name__ == "__main__":
    run_5y_nifty500_harness_training()
