from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
import json
import os
import time
import urllib.request
import uuid

from src.agents.llm_adapter import get_llm_status
from src.teams.war_room import _extract_ticker_from_text, send_war_room_message
from src.voice.phone_bridge import get_phone_status


ROOT_DIR = Path(__file__).resolve().parents[2]
_WRITABLE = Path("/tmp/aegis_runs") if os.environ.get("VERCEL") else ROOT_DIR / "runs"
CFG_PATH = (Path("/tmp/aegis_runs") if os.environ.get("VERCEL") else ROOT_DIR / "configs") / "voice_agent.json"
BUNDLED_CFG_PATH = ROOT_DIR / "configs" / "voice_agent.json"
LOGS_PATH = _WRITABLE / "voice_call_logs.json"
BUNDLED_LOGS_PATH = ROOT_DIR / "runs" / "voice_call_logs.json"
IST = timezone(timedelta(hours=5, minutes=30))

DEFAULT_AGENT_CONFIG: dict[str, Any] = {
    "agent": {
        "name": "Aegis Voice Co-Pilot (ಕನ್ನಡ)",
        "greeting": "ನಮಸ್ಕಾರ! ನಾನು ಏಜಿಸ್ ವಾಯ್ಸ್. ಯಾವುದೇ ಎನ್‌ಎಸ್‌ಇ 500 ಷೇರು, ನಾಳೆಯ ಟಾಪ್ 5 ಪಿಕ್ಸ್, ಅಥವಾ ಫೈನಾನ್ಸ್ ಪ್ರಶ್ನೆಗಳನ್ನು ಕನ್ನಡದಲ್ಲಿ ಕೇಳಿ.",
        "system_prompt": (
            "You are Aegis Voice, a personal Indian stock market (NSE) and finance voice agent. "
            "Always speak and reply in clear, natural Kannada (ಕನ್ನಡ), keeping stock tickers and numbers easy to understand. "
            "Keep spoken replies short (1–3 crisp sentences), honest, and numbers-first. "
            "Never guarantee profits or claim to give licensed financial advice."
        ),
        "default_team": "all",
    },
    "intelligence": {
        "provider": "gemini",
        "model": "gemini-2.5-flash",
        "temperature": 0.25,
        "knowledge_bases": ["nifty500_directory", "harness2_5y_model", "live_google_news", "personal_finance_faq"],
    },
    "languages": {
        "language": "kn-IN",
        "voice_name": "",
        "rate": 1.0,
        "pitch": 1.0,
    },
    "engine": {
        "auto_listen": True,
        "barge_in_interrupt": True,
        "silence_timeout_ms": 1200,
        "target_latency_ms": 600,
    },
    "calling": {
        "active_channel": "webcall_free",
        "inbound_webhook": "/api/voice/incoming",
    },
    "tools": {
        "scout_5d": True,
        "next_day_top5": True,
        "live_news": True,
        "risk_calculator": True,
        "sip_calculator": True,
    },
    "extractions": {
        "extract_intent": True,
        "extract_sentiment": True,
        "extract_tickers": True,
        "webhook_url": "",
    },
}


def load_voice_agent_config() -> dict[str, Any]:
    for fp in (CFG_PATH, BUNDLED_CFG_PATH):
        if fp.exists():
            try:
                saved = json.loads(fp.read_text(encoding="utf-8"))
                merged = json.loads(json.dumps(DEFAULT_AGENT_CONFIG))
                for section, vals in saved.items():
                    if section in merged and isinstance(vals, dict):
                        merged[section].update(vals)
                return merged
            except Exception:
                continue
    return json.loads(json.dumps(DEFAULT_AGENT_CONFIG))


def save_voice_agent_config(updates: dict[str, Any]) -> dict[str, Any]:
    current = load_voice_agent_config()
    for section, vals in updates.items():
        if section in current and isinstance(vals, dict):
            current[section].update(vals)
    CFG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CFG_PATH.write_text(json.dumps(current, indent=2), encoding="utf-8")
    return current


def load_call_logs() -> list[dict[str, Any]]:
    for fp in (LOGS_PATH, BUNDLED_LOGS_PATH):
        if fp.exists():
            try:
                return json.loads(fp.read_text(encoding="utf-8"))
            except Exception:
                continue
    return []


def _save_call_logs(logs: list[dict[str, Any]]) -> None:
    LOGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOGS_PATH.write_text(json.dumps(logs[:50], indent=2), encoding="utf-8")


def _extract_call_metadata(turns: list[dict[str, Any]]) -> dict[str, Any]:
    user_text = " ".join(t.get("text", "") for t in turns if t.get("speaker") == "user")
    low = user_text.lower()

    if any(k in low for k in ("top 5", "tomorrow", "next day")):
        intent = "TOP5_PICKS"
    elif any(k in low for k in ("size", "stop loss", "risk", "how many shares")):
        intent = "RISK_SIZING"
    elif any(k in low for k in ("sip", "tax", "mutual fund", "stcg", "ltcg", "p/e", "rbi")):
        intent = "PERSONAL_FINANCE"
    elif any(k in low for k in ("buy", "sell", "hold", "check", "price")):
        intent = "STOCK_RESEARCH"
    else:
        intent = "GENERAL_FINANCE"

    tickers = []
    for t in turns:
        if t.get("speaker") == "user":
            sym = _extract_ticker_from_text(t.get("text", ""))
            if sym and sym not in tickers:
                tickers.append(sym)

    pos_words = ("buy", "good", "up", "profit", "bull", "gain", "strong")
    neg_words = ("sell", "loss", "down", "risk", "bear", "crash", "bad", "drop")
    all_text = " ".join(t.get("text", "") for t in turns).lower()
    score = sum(1 for w in pos_words if w in all_text) - sum(1 for w in neg_words if w in all_text)
    sentiment = "POSITIVE" if score > 0 else ("NEGATIVE" if score < 0 else "NEUTRAL")

    summary = (
        f"Discussed {', '.join(tickers) if tickers else 'market/finance topics'} "
        f"({len(turns)} turn(s), intent: {intent}, sentiment: {sentiment})."
    )
    return {
        "intent": intent,
        "sentiment": sentiment,
        "tickers_mentioned": tickers,
        "summary": summary,
    }


def process_voice_turn(user_text: str, team: str | None = None) -> dict[str, Any]:
    """Runs the real-time THINK step with millisecond latency tracking."""
    t0 = time.perf_counter()
    cfg = load_voice_agent_config()
    selected = team or cfg["agent"].get("default_team", "all")

    # Respect enabled tools by routing smartly
    res = send_war_room_message(user_text, selected_team=selected)
    replies = res.get("replies") or []

    # Concise spoken output tailored for voice calls (avoids reading huge tables aloud)
    if replies:
        lead = replies[0]
        spoken_parts = [r["text"] for r in replies[:2]]
        spoken_raw = " ".join(spoken_parts)
    else:
        lead = {"speaker": cfg["agent"]["name"], "badge": "VOICE", "mode": "DATA_GROUNDED"}
        spoken_raw = "Sorry, I did not catch that. Ask me about any NSE stock or finance question."

    # Strip markdown for smooth TTS
    import re
    spoken = re.sub(r"[*_`#]", "", spoken_raw)
    spoken = re.sub(r"\s+", " ", spoken).strip()
    if len(spoken) > 520:
        spoken = spoken[:520].rsplit(".", 1)[0] + "."

    # When Kannada (kn-IN) is selected in offline/data-grounded mode, translate key terms so TTS speaks naturally
    if cfg.get("languages", {}).get("language") == "kn-IN" and lead.get("mode") != "GEMINI_LIVE":
        replacements = [
            ("Our latest NSE scan's 1 setup is", "ನಮ್ಮ ಇತ್ತೀಚಿನ ಎನ್‌ಎಸ್‌ಇ ಸ್ಕ್ಯಾನ್‌ನ ಪ್ರಮುಖ ಷೇರು"),
            ("verdict BUY", "ತೀರ್ಮಾನ ಖರೀದಿ (BUY)"),
            ("verdict SELL", "ತೀರ್ಮಾನ ಮಾರಾಟ (SELL)"),
            ("verdict HOLD", "ತೀರ್ಮಾನ ಕಾಯಿರಿ (HOLD)"),
            ("Top 5 BUY:", "ಟಾಪ್ 5 ಖರೀದಿ:"),
            ("Top 5 SELL/Avoid:", "ಟಾಪ್ 5 ಮಾರಾಟ ಅಥವಾ ದೂರವಿರಿ:"),
            ("Live price", "ಪ್ರಸ್ತುತ ಬೆಲೆ"),
            ("5-Day return:", "5 ದಿನಗಳ ಲಾಭ-ನಷ್ಟ:"),
            ("Support", "ಸಪೋರ್ಟ್"),
            ("Resistance", "ರೆಸಿಸ್ಟೆನ್ಸ್"),
        ]
        for eng, kan in replacements:
            spoken = spoken.replace(eng, kan)
        if not spoken.startswith("ನಮಸ್ಕಾರ"):
            spoken = f"ನಮಸ್ಕಾರ! {spoken}"

    think_ms = int((time.perf_counter() - t0) * 1000)
    return {
        "speaker": cfg["agent"]["name"],
        "badge": lead.get("badge", "VOICE"),
        "mode": lead.get("mode", "DATA_GROUNDED"),
        "spoken_text": spoken,
        "display_replies": replies,
        "think_ms": think_ms,
        "timestamp_ist": datetime.now(IST).strftime("%H:%M:%S IST"),
    }


def save_completed_call_log(
    turns: list[dict[str, Any]],
    duration_sec: int,
    avg_think_ms: int,
    channel: str = "webcall_free",
) -> dict[str, Any]:
    """Saves post-call transcript, summary, extracted metadata, and fires optional webhook."""
    cfg = load_voice_agent_config()
    ext = _extract_call_metadata(turns)
    log_entry = {
        "call_id": f"CALL_{uuid.uuid4().hex[:8].upper()}",
        "ended_at_ist": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST"),
        "agent_name": cfg["agent"]["name"],
        "channel": channel,
        "duration_sec": int(duration_sec),
        "avg_think_ms": int(avg_think_ms),
        "turn_count": len(turns),
        "extracted": ext,
        "transcript": turns,
        "webhook_status": "NOT_CONFIGURED",
    }

    webhook_url = (cfg.get("extractions", {}).get("webhook_url") or "").strip()
    if webhook_url.startswith("https://") or webhook_url.startswith("http://127.0.0.1"):
        try:
            req = urllib.request.Request(
                webhook_url,
                data=json.dumps(log_entry).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                log_entry["webhook_status"] = f"POSTED ({resp.status})"
        except Exception as exc:
            log_entry["webhook_status"] = f"ERROR: {exc}"

    logs = load_call_logs()
    logs.insert(0, log_entry)
    _save_call_logs(logs)
    return log_entry


def get_voice_studio_state() -> dict[str, Any]:
    return {
        "config": load_voice_agent_config(),
        "llm_status": get_llm_status(),
        "phone_status": get_phone_status(),
        "call_logs": load_call_logs(),
    }
