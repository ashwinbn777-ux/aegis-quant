from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import json
import os

from src.data.market_data import compute_indicators, fetch_bars_for_ticker
from src.teams.five_day_scout import SCOUT_UNIVERSE, _analyze_five_day_window


ROOT_DIR = Path(__file__).resolve().parents[2]
BACKTEST_FILE = (Path("/tmp/aegis_runs") if os.environ.get("VERCEL") else ROOT_DIR / "runs") / "scout_backtest.json"
BUNDLED_BACKTEST_FILE = ROOT_DIR / "runs" / "scout_backtest.json"


def _score_point_in_time(bars_slice: list[Any]) -> tuple[int, dict[str, int]]:
    """Scores the exact 6-factor 5-Day Scout scorecard strictly on bars_slice (zero look-ahead)."""
    ind = compute_indicators(bars_slice)
    tape = _analyze_five_day_window(bars_slice)
    price = ind["price"]

    r5 = tape["five_day_return_pct"]
    f1 = 20 if r5 >= 2.0 else (10 if r5 > 0.3 else (-20 if r5 <= -2.0 else (-10 if r5 < -0.3 else 0)))

    struct_raw = (tape["green_days"] - tape["red_days"]) + (tape["higher_highs"] + tape["higher_lows"] - 4)
    f2 = 15 if struct_raw >= 3 else (8 if struct_raw >= 1 else (-15 if struct_raw <= -3 else (-8 if struct_raw <= -1 else 0)))

    f3 = 15 if tape["volume_bias"] == "ACCUMULATION" else (-15 if tape["volume_bias"] == "DISTRIBUTION" else 0)

    if price > ind["sma_20"] and ind["sma_20"] > ind["sma_50"]:
        f4 = 20
    elif price < ind["sma_20"] and ind["sma_20"] < ind["sma_50"]:
        f4 = -20
    elif price > ind["sma_20"]:
        f4 = 8
    else:
        f4 = -8

    f5 = 15 if ind["macd_signal"] == "bullish" else (-15 if ind["macd_signal"] == "bearish" else 0)

    rsi = ind["rsi_14"]
    if 45 <= rsi <= 65:
        f6 = 15
    elif rsi > 72:
        f6 = -12
    elif rsi < 30:
        f6 = 8
    elif rsi < 45:
        f6 = -10
    else:
        f6 = 0

    factor_scores = {
        "5-Day Return": f1,
        "5-Day Structure": f2,
        "Volume Flow (5D)": f3,
        "SMA 20 / 50 Trend": f4,
        "MACD Momentum": f5,
        "RSI(14)": f6,
    }
    total = max(-100, min(100, sum(factor_scores.values())))
    return total, factor_scores


def run_scout_hit_rate_backtest(
    tickers: list[str] | None = None,
    round_trip_cost_bps: float = 10.0,
) -> dict[str, Any]:
    """Replays the 5-Day Scout scorecard on real 1Y history (non-overlapping 5-day horizons).
    Includes realistic Indian round-trip cost (default 10 bps = 0.10% for STT/brokerage/slippage).
    """
    targets = tickers or SCOUT_UNIVERSE
    cost_pct = round_trip_cost_bps / 100.0  # 10 bps -> 0.10%

    all_trades: list[dict[str, Any]] = []
    factor_stats: dict[str, dict[str, float]] = {
        name: {"hits": 0, "total": 0, "sum_ret": 0.0}
        for name in (
            "5-Day Return",
            "5-Day Structure",
            "Volume Flow (5D)",
            "SMA 20 / 50 Trend",
            "MACD Momentum",
            "RSI(14)",
        )
    }
    per_ticker: list[dict[str, Any]] = []
    errors: list[str] = []

    for sym in targets:
        try:
            bars, source, _ = fetch_bars_for_ticker(sym)
        except Exception as exc:
            errors.append(f"{sym}: {exc}")
            continue

        warmup = 50
        if len(bars) <= warmup + 10:
            continue

        ticker_trades = []
        # Step by 5 trading days for clean non-overlapping 5-day forward tests
        for t in range(warmup, len(bars) - 5, 5):
            slice_bars = bars[: t + 1]
            score, fscores = _score_point_in_time(slice_bars)
            entry = bars[t].close
            exit_p = bars[t + 5].close
            if entry <= 0:
                continue
            fwd_ret_pct = ((exit_p - entry) / entry) * 100.0

            # Track individual factor directional accuracy on EVERY 5-day window
            for fname, fval in fscores.items():
                if fval == 0:
                    continue
                dir_ret = fwd_ret_pct if fval > 0 else -fwd_ret_pct
                factor_stats[fname]["total"] += 1
                factor_stats[fname]["sum_ret"] += dir_ret
                if dir_ret > 0:
                    factor_stats[fname]["hits"] += 1

            # Actionable BUY (>= +35) or SELL/AVOID (<= -35)
            if score >= 35:
                action = "BUY"
                net_ret = fwd_ret_pct - cost_pct
            elif score <= -35:
                action = "SELL"
                net_ret = -fwd_ret_pct - cost_pct
            else:
                continue

            rec = {
                "ticker": sym,
                "entry_date": bars[t].date,
                "exit_date": bars[t + 5].date,
                "action": action,
                "score": score,
                "raw_fwd_5d_pct": round(fwd_ret_pct, 2),
                "net_return_pct": round(net_ret, 2),
                "win": net_ret > 0,
            }
            ticker_trades.append(rec)
            all_trades.append(rec)

        if ticker_trades:
            wins = sum(1 for x in ticker_trades if x["win"])
            avg_net = sum(x["net_return_pct"] for x in ticker_trades) / len(ticker_trades)
            per_ticker.append(
                {
                    "ticker": sym,
                    "source": source,
                    "signals": len(ticker_trades),
                    "buy_signals": sum(1 for x in ticker_trades if x["action"] == "BUY"),
                    "sell_signals": sum(1 for x in ticker_trades if x["action"] == "SELL"),
                    "win_rate_pct": round((wins / len(ticker_trades)) * 100.0, 1),
                    "avg_net_5d_pct": round(avg_net, 2),
                }
            )

    def _summarize(trades: list[dict[str, Any]]) -> dict[str, Any]:
        if not trades:
            return {"signals": 0, "win_rate_pct": 0.0, "avg_net_pct": 0.0, "avg_win_pct": 0.0, "avg_loss_pct": 0.0, "profit_factor": 0.0}
        wins = [t["net_return_pct"] for t in trades if t["net_return_pct"] > 0]
        losses = [t["net_return_pct"] for t in trades if t["net_return_pct"] <= 0]
        gross_win = sum(wins)
        gross_loss = abs(sum(losses))
        return {
            "signals": len(trades),
            "win_rate_pct": round((len(wins) / len(trades)) * 100.0, 1),
            "avg_net_pct": round(sum(t["net_return_pct"] for t in trades) / len(trades), 2),
            "avg_win_pct": round((gross_win / len(wins)) if wins else 0.0, 2),
            "avg_loss_pct": round((sum(losses) / len(losses)) if losses else 0.0, 2),
            "profit_factor": round((gross_win / gross_loss), 2) if gross_loss > 1e-9 else (9.99 if gross_win > 0 else 0.0),
        }

    buys = [t for t in all_trades if t["action"] == "BUY"]
    sells = [t for t in all_trades if t["action"] == "SELL"]
    per_ticker.sort(key=lambda r: r["avg_net_5d_pct"], reverse=True)

    factor_edge = []
    for fname, st in factor_stats.items():
        tot = int(st["total"])
        factor_edge.append(
            {
                "factor": fname,
                "samples": tot,
                "hit_rate_pct": round((st["hits"] / tot) * 100.0, 1) if tot else 0.0,
                "avg_dir_ret_5d_pct": round((st["sum_ret"] / tot), 2) if tot else 0.0,
            }
        )
    factor_edge.sort(key=lambda f: f["hit_rate_pct"], reverse=True)

    artifact = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "horizon_days": 5,
        "round_trip_cost_bps": round_trip_cost_bps,
        "tickers_tested": len(per_ticker),
        "overall": _summarize(all_trades),
        "buy_only": _summarize(buys),
        "sell_only": _summarize(sells),
        "per_ticker": per_ticker,
        "factor_edge": factor_edge,
        "recent_signals": sorted(all_trades, key=lambda t: t["exit_date"], reverse=True)[:15],
        "errors": errors,
        "note": (
            "Non-overlapping 5-trading-day forward test strictly using past bars up to each signal date "
            f"(net of {round_trip_cost_bps:.0f} bps Indian STT/brokerage/slippage estimate)."
        ),
    }
    BACKTEST_FILE.parent.mkdir(parents=True, exist_ok=True)
    BACKTEST_FILE.write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    return artifact


def load_scout_backtest() -> dict[str, Any]:
    for fp in (BACKTEST_FILE, BUNDLED_BACKTEST_FILE):
        if fp.exists():
            return json.loads(fp.read_text(encoding="utf-8"))
    return run_scout_hit_rate_backtest()


if __name__ == "__main__":
    res = run_scout_hit_rate_backtest()
    ov = res["overall"]
    print(f"5-Day Scout Hit-Rate Backtest ({res['tickers_tested']} NSE tickers, 10 bps cost):")
    print(f"  OVERALL | Signals: {ov['signals']} | Win Rate: {ov['win_rate_pct']}% | Avg Net 5D: {ov['avg_net_pct']:+.2f}% | PF: {ov['profit_factor']}")
    print(f"  BUY     | Signals: {res['buy_only']['signals']} | Win Rate: {res['buy_only']['win_rate_pct']}% | Avg Net 5D: {res['buy_only']['avg_net_pct']:+.2f}%")
    print(f"  SELL    | Signals: {res['sell_only']['signals']} | Win Rate: {res['sell_only']['win_rate_pct']}% | Avg Net 5D: {res['sell_only']['avg_net_pct']:+.2f}%")
    print("\nFactor Edge:")
    for f in res["factor_edge"]:
        print(f"  {f['factor']:18s} | Hit Rate: {f['hit_rate_pct']:5.1f}% | Avg Dir 5D: {f['avg_dir_ret_5d_pct']:+5.2f}% ({f['samples']} samples)")
