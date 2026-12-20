from __future__ import annotations

from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape
import base64
import json
import os
import re
import urllib.parse
import urllib.request

from src.teams.next_day_team import load_next_day_team
from src.teams.war_room import send_war_room_message


ROOT_DIR = Path(__file__).resolve().parents[2]
LOCAL_CFG_PATH = ROOT_DIR / "configs" / "phone.local.json"


def _load_phone_config() -> dict[str, str]:
    """Reads telephony settings from environment variables first, else local-only config."""
    file_cfg: dict[str, str] = {}
    if LOCAL_CFG_PATH.exists():
        try:
            file_cfg = json.loads(LOCAL_CFG_PATH.read_text(encoding="utf-8"))
        except Exception:
            file_cfg = {}

    return {
        "provider": (os.environ.get("VOICE_PROVIDER") or file_cfg.get("provider") or "sinch").strip().lower(),
        "sinch_app_key": (os.environ.get("VOICE_APPLICATION_KEY") or file_cfg.get("sinch_app_key") or "").strip(),
        "sinch_app_secret": (os.environ.get("VOICE_APPLICATION_SECRET") or file_cfg.get("sinch_app_secret") or "").strip(),
        "sinch_cli": (os.environ.get("SINCH_CLI") or file_cfg.get("sinch_cli") or "").strip(),
        "account_sid": (os.environ.get("TWILIO_ACCOUNT_SID") or file_cfg.get("account_sid") or "").strip(),
        "auth_token": (os.environ.get("TWILIO_AUTH_TOKEN") or file_cfg.get("auth_token") or "").strip(),
        "from_number": (os.environ.get("TWILIO_FROM_NUMBER") or file_cfg.get("from_number") or "").strip(),
        "to_number": (os.environ.get("USER_PHONE_NUMBER") or file_cfg.get("to_number") or "").strip(),
        "public_base_url": (os.environ.get("PUBLIC_WEBHOOK_URL") or file_cfg.get("public_base_url") or "").strip(),
    }


def _mask_phone(num: str) -> str:
    if not num:
        return "Not set"
    if len(num) <= 5:
        return num
    return f"{num[:3]} XXXXX {num[-5:]}"


def get_phone_status() -> dict[str, Any]:
    cfg = _load_phone_config()
    sinch_ready = all([cfg["sinch_app_key"], cfg["sinch_app_secret"], cfg["to_number"]])
    twilio_ready = all([cfg["account_sid"], cfg["auth_token"], cfg["from_number"], cfg["to_number"]])
    ready = sinch_ready or twilio_ready
    active_provider = "sinch" if sinch_ready else ("twilio" if twilio_ready else cfg["provider"])
    return {
        "provider": active_provider,
        "ready": ready,
        "from_number_masked": _mask_phone(cfg["sinch_cli"] if active_provider == "sinch" else cfg["from_number"]),
        "to_number_masked": _mask_phone(cfg["to_number"]),
        "has_public_webhook": bool(cfg["public_base_url"]),
        "local_config_file": str(LOCAL_CFG_PATH),
        "webhook_path": "/api/voice/incoming",
        "note": (
            f"Ready to ring {_mask_phone(cfg['to_number'])} via {active_provider.upper()}."
            if ready
            else f"Number saved locally ({_mask_phone(cfg['to_number'])}). Add sinch_app_key + sinch_app_secret (or Twilio keys) in configs/phone.local.json to enable live calls."
        ),
    }


def _strip_markdown(text: str) -> str:
    cleaned = re.sub(r"[*_`#]", "", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:900]


def build_briefing_twiml(public_base_url: str = "") -> str:
    """Builds spoken TwiML briefing for outbound calls with optional interactive follow-up."""
    nd = load_next_day_team()
    buys = [p["ticker"].replace(".NS", "") for p in nd.get("tomorrow_picks", {}).get("buy", [])[:5]]
    sells = [p["ticker"].replace(".NS", "") for p in nd.get("tomorrow_picks", {}).get("sell", [])[:5]]
    spoken = (
        f"Hello, this is your Aegis Quant AI War Room briefing. "
        f"Based on our 5-year Nifty 500 Harness model, tomorrow's top buy candidates are: {', '.join(buys)}. "
        f"And top sell or avoid candidates are: {', '.join(sells)}. "
        f"This is research and paper-mode analysis only, not financial advice."
    )
    if public_base_url:
        action_url = xml_escape(f"{public_base_url.rstrip('/')}/api/voice/incoming")
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<Response>"
            f'<Say voice="Polly.Aditi" language="en-IN">{xml_escape(spoken)}</Say>'
            f'<Gather input="speech" language="en-IN" speechTimeout="auto" action="{action_url}" method="POST">'
            '<Say voice="Polly.Aditi" language="en-IN">Ask me about any Indian stock or finance question after the beep.</Say>'
            "</Gather>"
            '<Say voice="Polly.Aditi" language="en-IN">No question heard. Goodbye!</Say>'
            "</Response>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f'<Say voice="Polly.Aditi" language="en-IN">{xml_escape(spoken)} Goodbye!</Say>'
        "</Response>"
    )


def handle_inbound_speech_twiml(speech_text: str, public_base_url: str = "") -> str:
    """Answers an inbound phone call (or follow-up question) using our live AI War Room."""
    query = (speech_text or "").strip()
    if not query:
        return build_briefing_twiml(public_base_url=public_base_url)

    res = send_war_room_message(query, selected_team="all")
    replies = res.get("replies") or []
    combined = " ".join(f"{r['speaker']} says: {_strip_markdown(r['text'])}" for r in replies[:2])
    spoken = combined or "I could not generate a response right now. Please try again."

    cfg_url = public_base_url or _load_phone_config()["public_base_url"]
    if cfg_url:
        action_url = xml_escape(f"{cfg_url.rstrip('/')}/api/voice/incoming")
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<Response>"
            f'<Say voice="Polly.Aditi" language="en-IN">{xml_escape(spoken)}</Say>'
            f'<Gather input="speech" language="en-IN" speechTimeout="auto" action="{action_url}" method="POST">'
            '<Say voice="Polly.Aditi" language="en-IN">Ask another question, or hang up to end.</Say>'
            "</Gather>"
            '<Say voice="Polly.Aditi" language="en-IN">Thank you for calling Aegis Quant. Goodbye!</Say>'
            "</Response>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f'<Say voice="Polly.Aditi" language="en-IN">{xml_escape(spoken)} Goodbye!</Say>'
        "</Response>"
    )


def place_outbound_call(custom_message: str = "") -> dict[str, Any]:
    """Triggers a real outbound phone call via Sinch Voice API (preferred) or Twilio."""
    cfg = _load_phone_config()
    sinch_ready = all([cfg["sinch_app_key"], cfg["sinch_app_secret"], cfg["to_number"]])
    twilio_ready = all([cfg["account_sid"], cfg["auth_token"], cfg["from_number"], cfg["to_number"]])

    if sinch_ready:
        nd = load_next_day_team()
        buys = [p["ticker"].replace(".NS", "") for p in nd.get("tomorrow_picks", {}).get("buy", [])[:5]]
        sells = [p["ticker"].replace(".NS", "") for p in nd.get("tomorrow_picks", {}).get("sell", [])[:5]]
        spoken = _strip_markdown(
            custom_message
            or (
                f"Hello, this is your Aegis Quant AI War Room briefing. "
                f"Tomorrow's top buy candidates are: {', '.join(buys)}. "
                f"Top sell or avoid candidates are: {', '.join(sells)}. "
                f"Research and paper-mode only, not financial advice."
            )
        )
        tts_body: dict[str, Any] = {
            "method": "ttsCallout",
            "ttsCallout": {
                "destination": {"type": "number", "endpoint": cfg["to_number"]},
                "locale": "en-IN",
                "text": spoken,
            },
        }
        if cfg["sinch_cli"]:
            tts_body["ttsCallout"]["cli"] = cfg["sinch_cli"]
        auth = base64.b64encode(f"{cfg['sinch_app_key']}:{cfg['sinch_app_secret']}".encode("utf-8")).decode("ascii")
        req = urllib.request.Request(
            "https://calling.api.sinch.com/calling/v1/callouts",
            data=json.dumps(tts_body).encode("utf-8"),
            headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {
            "provider": "sinch",
            "call_sid": data.get("callId"),
            "status": "initiated",
            "to_masked": _mask_phone(cfg["to_number"]),
            "from_masked": _mask_phone(cfg["sinch_cli"]),
        }

    if not twilio_ready:
        raise ValueError(
            "Add sinch_app_key + sinch_app_secret (or Twilio credentials) in configs/phone.local.json "
            "or set VOICE_APPLICATION_KEY / VOICE_APPLICATION_SECRET env vars locally."
        )

    if custom_message.strip():
        twiml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<Response><Say voice="Polly.Aditi" language="en-IN">{xml_escape(_strip_markdown(custom_message))}</Say></Response>'
        )
    else:
        twiml = build_briefing_twiml(public_base_url=cfg["public_base_url"])

    url = f"https://api.twilio.com/2010-04-01/Accounts/{cfg['account_sid']}/Calls.json"
    form_data = urllib.parse.urlencode(
        {
            "To": cfg["to_number"],
            "From": cfg["from_number"],
            "Twiml": twiml,
        }
    ).encode("utf-8")

    auth = base64.b64encode(f"{cfg['account_sid']}:{cfg['auth_token']}".encode("utf-8")).decode("ascii")
    req = urllib.request.Request(
        url,
        data=form_data,
        headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    return {
        "call_sid": data.get("sid"),
        "status": data.get("status"),
        "to_masked": _mask_phone(cfg["to_number"]),
        "from_masked": _mask_phone(cfg["from_number"]),
    }
