from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import json
import math
import os

from src.data.market_data import (
    OHLCVBar,
    TEST_CSV,
    TRAIN_CSV,
    compute_macd_state,
    compute_rsi,
    load_nse_csv,
)


ROOT_DIR = Path(__file__).resolve().parents[2]
MODEL_PATH = (Path("/tmp/aegis_runs") if os.environ.get("VERCEL") else ROOT_DIR / "runs") / "trained_model.json"
BUNDLED_MODEL_PATH = ROOT_DIR / "runs" / "trained_model.json"


def _compute_metrics(equity: list[float]) -> dict[str, float]:
    """Computes annualized return %, Sharpe ratio, and max drawdown % from daily equity curve."""
    if len(equity) < 2:
        return {"arr_pct": 0.0, "total_return_pct": 0.0, "sharpe": 0.0, "mdd_pct": 0.0}

    daily_rets = []
    for i in range(1, len(equity)):
        prev = equity[i - 1]
        daily_rets.append((equity[i] - prev) / prev if prev > 0 else 0.0)

    total_ret = (equity[-1] / equity[0]) - 1.0
    n_days = len(daily_rets)
    arr = ((1.0 + total_ret) ** (252.0 / max(1, n_days))) - 1.0

    mean_r = sum(daily_rets) / n_days
    var_r = sum((r - mean_r) ** 2 for r in daily_rets) / max(1, n_days - 1)
    std_r = math.sqrt(var_r)
    sharpe = (mean_r / std_r) * math.sqrt(252.0) if std_r > 1e-12 else 0.0

    peak = equity[0]
    mdd = 0.0
    for val in equity:
        if val > peak:
            peak = val
        dd = (peak - val) / peak if peak > 0 else 0.0
        if dd > mdd:
            mdd = dd

    return {
        "arr_pct": round(arr * 100.0, 2),
        "total_return_pct": round(total_ret * 100.0, 2),
        "sharpe": round(sharpe, 2),
        "mdd_pct": round(mdd * 100.0, 2),
    }


def _simulate_strategy(
    bars: list[OHLCVBar],
    strategy: str,
    params: dict[str, Any] | None = None,
    cost_bps: float = 5.0,
) -> tuple[dict[str, float], list[dict[str, Any]]]:
    """Simulates a daily long/cash strategy with transaction costs (default 5 bps per switch)."""
    p = params or {}
    rsi_entry = float(p.get("rsi_entry", 48.0))
    rsi_exit = float(p.get("rsi_exit", 72.0))
    vol_cap = float(p.get("vol_cap", 0.22))
    fee = cost_bps / 10000.0

    closes = [b.close for b in bars]
    warmup = 50
    if len(bars) <= warmup + 5:
        warmup = min(15, len(bars) - 2)

    equity = [100.0]
    curve = [{"date": bars[warmup].date, "equity": 100.0, "position": 0.0}]
    pos = 0.0  # 0.0 = cash, 0.5 = half risk, 1.0 = full long

    for i in range(warmup + 1, len(bars)):
        hist = closes[:i]  # Strict point-in-time: decides using data up to bar i-1!
        prev_close = closes[i - 1]
        today_ret = (closes[i] - prev_close) / prev_close if prev_close > 0 else 0.0

        sma20 = sum(hist[-20:]) / min(20, len(hist))
        sma50 = sum(hist[-50:]) / min(50, len(hist))
        rsi = compute_rsi(hist[-60:], 14)
        _, _, macd_state = compute_macd_state(hist[-80:])

        # 20-day realized annualized vol
        w = hist[-21:]
        r_w = [(w[k] - w[k - 1]) / w[k - 1] for k in range(1, len(w)) if w[k - 1] > 0]
        if len(r_w) >= 2:
            m = sum(r_w) / len(r_w)
            ann_vol = math.sqrt(sum((x - m) ** 2 for x in r_w) / (len(r_w) - 1)) * math.sqrt(252.0)
        else:
            ann_vol = 0.15

        if strategy == "Buy & Hold":
            target_pos = 1.0
        elif strategy == "SMA 20/50":
            target_pos = 1.0 if sma20 > sma50 else 0.0
        elif strategy == "MACD":
            target_pos = 1.0 if macd_state == "bullish" else 0.0
        elif strategy == "RSI 14":
            target_pos = 1.0 if rsi < 68 and rsi > 35 else (0.0 if rsi > 72 else pos)
        else:
            # Multi-Agent Consensus (Trend + Momentum + Debate + 3-Persona Risk Vol Cap)
            votes = 0
            votes += 1 if hist[-1] > sma20 else -1
            votes += 1 if sma20 > sma50 else -1
            votes += 1 if macd_state == "bullish" else (-1 if macd_state == "bearish" else 0)
            votes += 1 if rsi >= rsi_entry and rsi <= rsi_exit else (-1 if rsi > rsi_exit else 0)

            if votes >= 2:
                target_pos = 1.0
            elif votes >= 1:
                target_pos = 0.5
            else:
                target_pos = 0.0

            # Conservative Risk Agent volatility ceiling
            if ann_vol > vol_cap and target_pos > 0.5:
                target_pos = 0.5

        turnover = abs(target_pos - pos)
        net_ret = target_pos * today_ret - turnover * fee
        pos = target_pos
        new_eq = equity[-1] * (1.0 + net_ret)
        equity.append(new_eq)
        curve.append({"date": bars[i].date, "equity": round(new_eq, 2), "position": pos})

    return _compute_metrics(equity), curve


def _extract_real_memory_lessons(bars: list[OHLCVBar], label: str) -> list[dict[str, Any]]:
    """Extracts factual episodic memory lessons from real NIFTY 50 moves."""
    if len(bars) < 25:
        return []

    best_day = max(range(1, len(bars)), key=lambda i: (bars[i].close - bars[i - 1].close) / bars[i - 1].close)
    worst_day = min(range(1, len(bars)), key=lambda i: (bars[i].close - bars[i - 1].close) / bars[i - 1].close)

    best_pct = (bars[best_day].close - bars[best_day - 1].close) / bars[best_day - 1].close * 100.0
    worst_pct = (bars[worst_day].close - bars[worst_day - 1].close) / bars[worst_day - 1].close * 100.0

    # Max peak-to-trough drawdown in period
    peak_bar = bars[0]
    max_dd = 0.0
    dd_peak_date, dd_trough_date = bars[0].date, bars[0].date
    for b in bars:
        if b.close > peak_bar.close:
            peak_bar = b
        dd = (peak_bar.close - b.close) / peak_bar.close
        if dd > max_dd:
            max_dd = dd
            dd_peak_date = peak_bar.date
            dd_trough_date = b.date

    return [
        {
            "ticker": "^NSEI",
            "date": bars[best_day].date,
            "tag": f"{label} Best Rally",
            "lesson": f"Largest single-day surge: NIFTY 50 closed at {bars[best_day].close:,.2f} ({best_pct:+.2f}%) with turnover ₹{(bars[best_day].turnover_cr or 0):,.1f} Cr.",
            "delta": f"{best_pct:+.2f}%",
        },
        {
            "ticker": "^NSEI",
            "date": bars[worst_day].date,
            "tag": f"{label} Shock Drop",
            "lesson": f"Largest single-day drop: NIFTY 50 fell to {bars[worst_day].close:,.2f} ({worst_pct:+.2f}%); triggers Conservative Risk Agent volatility trim.",
            "delta": f"{worst_pct:+.2f}%",
        },
        {
            "ticker": "^NSEI",
            "date": dd_trough_date,
            "tag": f"{label} Max Drawdown",
            "lesson": f"Peak-to-trough pullback from {dd_peak_date} to {dd_trough_date} reached -{max_dd * 100:.2f}%. Trend filter moves to cash during sustained SMA20 < SMA50 regimes.",
            "delta": f"-{max_dd * 100:.2f}%",
        },
    ]


def train_and_evaluate() -> dict[str, Any]:
    """Calibrates Multi-Agent parameters on 2024-2025 CSV, tests out-of-sample on 2025-2026 CSV."""
    train_bars = load_nse_csv(TRAIN_CSV)
    test_bars = load_nse_csv(TEST_CSV)

    # Grid search strictly on in-sample training data (2024-2025)
    best_score = -1e9
    best_params = {"rsi_entry": 48.0, "rsi_exit": 72.0, "vol_cap": 0.22}
    best_train_metrics: dict[str, float] = {}

    for rsi_entry in (40.0, 45.0, 48.0, 52.0):
        for rsi_exit in (68.0, 72.0, 76.0):
            for vol_cap in (0.14, 0.18, 0.22):
                params = {"rsi_entry": rsi_entry, "rsi_exit": rsi_exit, "vol_cap": vol_cap}
                m, _ = _simulate_strategy(train_bars, "Multi-Agent", params)
                score = m["sharpe"] - 0.08 * m["mdd_pct"]
                if score > best_score:
                    best_score = score
                    best_params = params
                    best_train_metrics = m

    strategies = ["Multi-Agent", "Buy & Hold", "SMA 20/50", "MACD", "RSI 14"]

    # Evaluate on BOTH periods (warmup from end of train_bars for clean out-of-sample start!)
    combined_for_test = train_bars[-50:] + test_bars
    train_results: dict[str, dict[str, float]] = {}
    test_results: dict[str, dict[str, float]] = {}
    train_curves: dict[str, list[dict[str, Any]]] = {}
    test_curves: dict[str, list[dict[str, Any]]] = {}

    for strat in strategies:
        p = best_params if strat == "Multi-Agent" else None
        tr_m, tr_c = _simulate_strategy(train_bars, strat, p)
        te_m, te_c = _simulate_strategy(combined_for_test, strat, p)
        train_results[strat] = tr_m
        test_results[strat] = te_m
        if strat in ("Multi-Agent", "Buy & Hold"):
            train_curves[strat] = tr_c
            test_curves[strat] = te_c

    artifact = {
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "train_period": f"{train_bars[0].date} to {train_bars[-1].date} ({len(train_bars)} days)",
        "test_period": f"{test_bars[0].date} to {test_bars[-1].date} ({len(test_bars)} days)",
        "best_params": best_params,
        "best_train_score": round(best_score, 3),
        "strategies": strategies,
        "cost_bps": 5.0,
        "datasets": {
            "train": {
                "label": "Train (2024–2025 CSV)",
                "period": f"{train_bars[0].date} → {train_bars[-1].date}",
                "arr": [train_results[s]["arr_pct"] for s in strategies],
                "total_return": [train_results[s]["total_return_pct"] for s in strategies],
                "sharpe": [train_results[s]["sharpe"] for s in strategies],
                "mdd": [train_results[s]["mdd_pct"] for s in strategies],
                "equity_curve": train_curves,
            },
            "test": {
                "label": "Out-of-Sample Test (2025–2026 CSV)",
                "period": f"{test_bars[0].date} → {test_bars[-1].date}",
                "arr": [test_results[s]["arr_pct"] for s in strategies],
                "total_return": [test_results[s]["total_return_pct"] for s in strategies],
                "sharpe": [test_results[s]["sharpe"] for s in strategies],
                "mdd": [test_results[s]["mdd_pct"] for s in strategies],
                "equity_curve": test_curves,
            },
        },
        "memory_log": (
            _extract_real_memory_lessons(test_bars, "2025–26")
            + _extract_real_memory_lessons(train_bars, "2024–25")
        ),
    }

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    MODEL_PATH.write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    return artifact


def load_trained_model() -> dict[str, Any]:
    for fp in (MODEL_PATH, BUNDLED_MODEL_PATH):
        if fp.exists():
            return json.loads(fp.read_text(encoding="utf-8"))
    return train_and_evaluate()


if __name__ == "__main__":
    res = train_and_evaluate()
    print(f"Trained on {res['train_period']}")
    print(f"Tested  on {res['test_period']}")
    print(f"Best calibrated params: {res['best_params']}")
    for split in ("train", "test"):
        d = res["datasets"][split]
        print(f"\n=== {d['label']} ({d['period']}) ===")
        for i, s in enumerate(res["strategies"]):
            print(
                f"  {s:12s} | ARR: {d['arr'][i]:+6.2f}% | Total: {d['total_return'][i]:+6.2f}% | "
                f"Sharpe: {d['sharpe'][i]:+5.2f} | MDD: {d['mdd'][i]:5.2f}%"
            )
