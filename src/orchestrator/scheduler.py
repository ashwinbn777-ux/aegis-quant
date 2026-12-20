from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
import json
import os
import threading
import time

from src.teams.five_day_scout import load_saved_scout, scan_universe_and_watch


ROOT_DIR = Path(__file__).resolve().parents[2]
HISTORY_FILE = (Path("/tmp/aegis_runs") if os.environ.get("VERCEL") else ROOT_DIR / "runs") / "watch_history.json"
BUNDLED_HISTORY_FILE = ROOT_DIR / "runs" / "watch_history.json"
IST = timezone(timedelta(hours=5, minutes=30))


def _next_post_market_ist(now_ist: datetime | None = None) -> datetime:
    """Returns the next weekday 16:00 IST (post-NSE close) timestamp."""
    cur = now_ist or datetime.now(IST)
    target = cur.replace(hour=16, minute=0, second=0, microsecond=0)
    if target <= cur:
        target += timedelta(days=1)
    while target.weekday() >= 5:  # Skip Saturday (5) and Sunday (6)
        target += timedelta(days=1)
    return target


def _load_history() -> dict[str, Any]:
    for fp in (HISTORY_FILE, BUNDLED_HISTORY_FILE):
        if fp.exists():
            return json.loads(fp.read_text(encoding="utf-8"))
    return {
        "enabled": True,
        "schedule_ist": "Mon–Fri 16:00 IST (post-NSE close)",
        "last_run_at": None,
        "last_status": "IDLE",
        "alerts": [],
        "snapshots": [],
    }


def _save_history(data: dict[str, Any]) -> None:
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def run_post_market_refresh(trigger: str = "MANUAL") -> dict[str, Any]:
    """Scans the NSE universe, diffs against previous watch verdicts, and logs actionable alerts."""
    prev_scout = load_saved_scout() if (ROOT_DIR / "runs" / "scout_watches.json").exists() else {"leaderboard": []}
    prev_map = {r["ticker"]: r for r in prev_scout.get("leaderboard", [])}

    fresh = scan_universe_and_watch()
    now_ist = datetime.now(IST)
    alerts: list[dict[str, Any]] = []

    for r in fresh.get("leaderboard", []):
        sym = r["ticker"]
        old = prev_map.get(sym)
        if old and old.get("action") != r.get("action"):
            alerts.append(
                {
                    "time_ist": now_ist.strftime("%Y-%m-%d %H:%M IST"),
                    "ticker": sym,
                    "type": "SIGNAL_FLIP",
                    "severity": "HIGH",
                    "message": f"{sym} flipped from {old.get('action')} ({old.get('score'):+d}) → {r.get('action')} ({r.get('score'):+d}).",
                }
            )
        # Support/Resistance alert checks
        if r["price"] <= r["support_5d"] * 1.003:
            alerts.append(
                {
                    "time_ist": now_ist.strftime("%Y-%m-%d %H:%M IST"),
                    "ticker": sym,
                    "type": "NEAR_SUPPORT",
                    "severity": "WARN",
                    "message": f"{sym} closing near 5D support (₹{r['price']:,.2f} vs ₹{r['support_5d']:,.2f}).",
                }
            )
        elif r["price"] >= r["resistance_5d"] * 0.997:
            alerts.append(
                {
                    "time_ist": now_ist.strftime("%Y-%m-%d %H:%M IST"),
                    "ticker": sym,
                    "type": "NEAR_RESISTANCE",
                    "severity": "INFO",
                    "message": f"{sym} testing 5D resistance breakout (₹{r['price']:,.2f} vs ₹{r['resistance_5d']:,.2f}).",
                }
            )

    hist = _load_history()
    hist["last_run_at"] = now_ist.strftime("%Y-%m-%d %H:%M:%S IST")
    hist["last_status"] = f"OK ({trigger}, {len(fresh.get('leaderboard', []))} stocks)"
    hist["alerts"] = (alerts + hist.get("alerts", []))[:40]
    hist["snapshots"] = (
        [
            {
                "timestamp_ist": now_ist.strftime("%Y-%m-%d %H:%M IST"),
                "trigger": trigger,
                "top_pick": fresh["top_pick"]["ticker"] if fresh.get("top_pick") else None,
                "top_action": fresh["top_pick"]["action"] if fresh.get("top_pick") else None,
                "alerts_count": len(alerts),
            }
        ]
        + hist.get("snapshots", [])
    )[:20]
    _save_history(hist)
    return {"scout": fresh, "scheduler": get_scheduler_status()}


def get_scheduler_status() -> dict[str, Any]:
    hist = _load_history()
    hist["next_run_ist"] = _next_post_market_ist().strftime("%Y-%m-%d %H:%M IST")
    return hist


def start_background_scheduler() -> None:
    """Starts a lightweight daemon thread that automatically runs at 16:00 IST on weekdays."""
    def _loop() -> None:
        last_run_date = ""
        while True:
            now_ist = datetime.now(IST)
            today_key = now_ist.strftime("%Y-%m-%d")
            if (
                now_ist.weekday() < 5
                and now_ist.hour == 16
                and now_ist.minute == 0
                and last_run_date != today_key
            ):
                last_run_date = today_key
                try:
                    run_post_market_refresh(trigger="AUTO_1600_IST")
                except Exception:
                    pass
            time.sleep(30)

    t = threading.Thread(target=_loop, daemon=True, name="aegis-post-market-scheduler")
    t.start()
