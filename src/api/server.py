from __future__ import annotations

from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse
import json
import mimetypes
import os
import uuid

from src.agents.analysts import run_parallel_analysts
from src.agents.llm_adapter import generate_gemini_research_memo, get_llm_status
from src.agents.research import run_dialectical_research
from src.agents.risk import run_risk_team
from src.agents.trading import run_fund_manager_agent, run_trader_agent
from src.backtest.scout_backtest import load_scout_backtest, run_scout_hit_rate_backtest
from src.backtest.trainer import load_trained_model, train_and_evaluate
from src.books.ledger import ThreeBookLedger
from src.controls.compliance import run_pre_trade_compliance
from src.data.live_news import fetch_live_nse_news
from src.data.market_data import (
    NIFTY500_TICKERS,
    SECURITY_MASTER,
    fetch_point_in_time_snapshot,
    list_universe,
)
from src.orchestrator.pipeline import load_yaml
from src.orchestrator.scheduler import (
    get_scheduler_status,
    run_post_market_refresh,
    start_background_scheduler,
)
from src.schemas.models import AuditPacket, ExecutionRelease
from src.teams.daily_email_report import generate_daily_report
from src.teams.five_day_scout import (
    load_saved_scout,
    scan_universe_and_watch,
    watch_single_ticker,
)
from src.teams.next_day_team import (
    load_next_day_team,
    run_two_year_self_learning_replay,
)
from src.teams.war_room import (
    clear_war_room_chat,
    get_war_room_state,
    send_war_room_message,
)
from src.voice.phone_bridge import (
    get_phone_status,
    handle_inbound_speech_twiml,
    place_outbound_call,
)
from src.voice.voice_studio import (
    get_voice_studio_state,
    process_voice_turn,
    save_completed_call_log,
    save_voice_agent_config,
)


ROOT_DIR = Path(__file__).resolve().parents[2]
RUNS_DIR = Path("/tmp/aegis_runs") if os.environ.get("VERCEL") else ROOT_DIR / "runs"
BUNDLED_RUNS_DIR = ROOT_DIR / "runs"
WEB_DIR = ROOT_DIR / "web"
IPS_PATH = ROOT_DIR / "configs" / "ips_default.yaml"
WF_PATH = ROOT_DIR / "configs" / "workflow_config.yaml"
MCP_CONFIG_PATH = ROOT_DIR / "configs" / "nse_mcp_config.json"


def execute_pipeline_for_api(
    ticker: str,
    as_of: str | None = None,
    auto_approve_paper: bool = False,
    settle_t1: bool = False,
) -> AuditPacket:
    ips = load_yaml(IPS_PATH)
    wf = load_yaml(WF_PATH)
    debate_rounds = int(wf.get("orchestrator", {}).get("debate_rounds", 2))
    starting_cash = float(ips.get("mandate", {}).get("starting_cash", 1000000.0))
    max_order_pct = float(ips.get("limits", {}).get("max_order_pct_of_nav", 0.15))
    named_officer = str(ips.get("governance", {}).get("named_fiduciary_role", "Designated Portfolio Officer"))

    ledger = ThreeBookLedger(starting_cash=starting_cash)
    snapshot = fetch_point_in_time_snapshot(ticker, as_of=as_of)
    nav_usd = ledger.ibor.total_nav({snapshot.ticker: snapshot.price})
    current_pos_val = ledger.ibor.position_value(snapshot.ticker, snapshot.price)

    reports = run_parallel_analysts(snapshot)
    brief = run_dialectical_research(snapshot, reports, rounds=debate_rounds)
    proposal = run_trader_agent(snapshot, brief, nav_usd=nav_usd, max_order_pct=max_order_pct)
    risk = run_risk_team(snapshot, proposal, nav_usd=nav_usd, max_order_pct=max_order_pct)
    compliance = run_pre_trade_compliance(
        proposal=proposal,
        nav_usd=nav_usd,
        cash_usd=ledger.ibor.cash_usd,
        current_position_value_usd=current_pos_val,
        ips=ips,
    )
    decision = run_fund_manager_agent(proposal, risk, compliance)

    now_iso = datetime.now(timezone.utc).isoformat()
    if auto_approve_paper and compliance.status != "BLOCK":
        dec_status = "APPROVED"
        notes = "Auto-approved in paper-trading mode (no live order released)."
    else:
        dec_status = "PENDING_HUMAN_GATE"
        notes = "Awaiting named human officer review and sign-off."

    release = ExecutionRelease(
        decision=decision.model_copy(update={"status": dec_status}),
        approved_by=named_officer,
        approved_at=now_iso,
        notes=notes,
        is_live_order=False,
    )

    ledger.record_execution(release, settle_now=settle_t1)
    recon_breaks = ledger.reconcile_ibor_abor({snapshot.ticker: snapshot.price})

    safe_ticker = snapshot.ticker.replace("^", "IDX_").replace(".", "_")
    run_id = f"{safe_ticker}_{snapshot.as_of}_{uuid.uuid4().hex[:6]}"
    packet = AuditPacket(
        run_id=run_id,
        created_at=now_iso,
        ticker=snapshot.ticker,
        as_of=snapshot.as_of,
        snapshot=snapshot,
        analyst_reports=reports,
        research_brief=brief,
        trade_proposal=proposal,
        risk_deliberation=risk,
        compliance_check=compliance,
        allocation_decision=decision,
        human_release=release,
        recon_breaks=recon_breaks,
    )

    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    (RUNS_DIR / f"{run_id}.json").write_text(packet.model_dump_json(indent=2), encoding="utf-8")
    return packet


def seed_real_runs() -> None:
    """Seeds real runs from NSE CSV (^NSEI) and live Yahoo Finance (RELIANCE.NS, TCS.NS)."""
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    existing = list(RUNS_DIR.glob("*.json"))
    # Filter out trained_model.json
    run_files = [p for p in existing if p.name != "trained_model.json"]
    if not run_files:
        for sym, auto in (("^NSEI", False), ("RELIANCE.NS", False), ("TCS.NS", False)):
            try:
                execute_pipeline_for_api(sym, auto_approve_paper=auto, settle_t1=False)
            except Exception as exc:
                print(f"Warning seeding {sym}: {exc}")


def load_all_runs() -> list[dict[str, Any]]:
    seen: set[str] = set()
    packets: list[dict[str, Any]] = []
    search_dirs = [RUNS_DIR] + ([BUNDLED_RUNS_DIR] if BUNDLED_RUNS_DIR != RUNS_DIR else [])
    for folder in search_dirs:
        if not folder.exists():
            continue
        for path in sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            if path.name in {"trained_model.json", "scout_watches.json", "scout_backtest.json", "next_day_team.json", "harness_experience_library.json", "watch_history.json", "war_room_chat.json"}:
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                rid = data.get("run_id")
                if rid and rid not in seen:
                    seen.add(rid)
                    packets.append(data)
            except Exception:
                continue
    return packets


def update_gate_decision(
    run_id: str,
    action: str,
    final_qty: int | None = None,
    notes: str = "",
    officer: str = "Designated Portfolio Officer",
) -> dict[str, Any]:
    path = RUNS_DIR / f"{run_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Run {run_id} not found")

    packet = AuditPacket.model_validate_json(path.read_text(encoding="utf-8"))
    qty = packet.allocation_decision.final_quantity if final_qty is None else max(0, int(final_qty))
    notional = round(qty * packet.snapshot.price, 2)
    status = "APPROVED" if action.upper() == "APPROVE" else "REJECTED"
    side = packet.allocation_decision.final_side if qty > 0 else "HOLD"

    updated_dec = packet.allocation_decision.model_copy(
        update={
            "final_quantity": qty,
            "final_side": side,
            "estimated_notional_usd": notional,
            "status": status,
        }
    )
    updated_release = ExecutionRelease(
        decision=updated_dec,
        approved_by=officer,
        approved_at=datetime.now(timezone.utc).isoformat(),
        notes=notes or f"{status.title()} via Aegis Quant Human Fiduciary Gate (paper mode).",
        is_live_order=False,
    )

    ips = load_yaml(IPS_PATH)
    starting_cash = float(ips.get("mandate", {}).get("starting_cash", 1000000.0))
    ledger = ThreeBookLedger(starting_cash=starting_cash)
    ledger.record_execution(updated_release, settle_now=False)
    recon_breaks = ledger.reconcile_ibor_abor({packet.ticker: packet.snapshot.price})

    updated = packet.model_copy(
        update={
            "allocation_decision": updated_dec,
            "human_release": updated_release,
            "recon_breaks": recon_breaks,
        }
    )
    path.write_text(updated.model_dump_json(indent=2), encoding="utf-8")
    return updated.model_dump()


def reconcile_run(run_id: str, settle_t1: bool) -> dict[str, Any]:
    path = RUNS_DIR / f"{run_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"Run {run_id} not found")

    packet = AuditPacket.model_validate_json(path.read_text(encoding="utf-8"))
    ips = load_yaml(IPS_PATH)
    starting_cash = float(ips.get("mandate", {}).get("starting_cash", 1000000.0))
    ledger = ThreeBookLedger(starting_cash=starting_cash)
    ledger.record_execution(packet.human_release, settle_now=settle_t1)
    recon_breaks = ledger.reconcile_ibor_abor({packet.ticker: packet.snapshot.price})

    updated = packet.model_copy(update={"recon_breaks": recon_breaks})
    path.write_text(updated.model_dump_json(indent=2), encoding="utf-8")
    return {
        "packet": updated.model_dump(),
        "ibor": {
            "cash_usd": ledger.ibor.cash_usd,
            "positions": ledger.ibor.positions,
        },
        "abor": {
            "cash_usd": ledger.abor.cash_usd,
            "positions": ledger.abor.positions,
        },
    }


def _load_mcp_config() -> dict[str, Any]:
    if MCP_CONFIG_PATH.exists():
        return json.loads(MCP_CONFIG_PATH.read_text(encoding="utf-8"))
    return {"mcpServers": {}}


class AegisHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length == 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        path = (qs.get("__path") or [parsed.path])[0]

        if path == "/api/runs":
            return self._send_json({"runs": load_all_runs()})
        if path == "/api/universe":
            q = (qs.get("q") or [""])[0]
            sector = (qs.get("sector") or [""])[0]
            limit = int((qs.get("limit") or ["501"])[0])
            return self._send_json(list_universe(query=q, sector=sector, limit=limit))
        if path == "/api/scout":
            return self._send_json({"scout": load_saved_scout()})
        if path == "/api/scout/backtest":
            return self._send_json({"scout_backtest": load_scout_backtest()})
        if path == "/api/next-day":
            return self._send_json({"next_day": load_next_day_team()})
        if path == "/api/chat":
            return self._send_json(get_war_room_state())
        if path == "/api/voice/status":
            return self._send_json({"phone": get_phone_status()})
        if path == "/api/voice-studio":
            return self._send_json(get_voice_studio_state())
        if path == "/api/scout/news":
            ticker = (qs.get("ticker") or ["LT.NS"])[0].upper()
            news = fetch_live_nse_news(ticker, limit=6)
            scout = load_saved_scout()
            match = next((r for r in scout.get("leaderboard", []) if r["ticker"] == ticker), scout.get("top_pick"))
            if match:
                llm_memo = generate_gemini_research_memo(
                    ticker=match["ticker"],
                    outlook=match["outlook"],
                    action=match["action"],
                    score=match["score"],
                    indicators=match["indicators"],
                    five_day_tape=match["tape"],
                    articles=news["articles"],
                )
            else:
                llm_memo = {"mode": "DETERMINISTIC_FALLBACK", "model": "none", "memo": "Run a scout scan first."}
            return self._send_json({"news": news, "llm_memo": llm_memo, "llm_status": get_llm_status()})
        if path == "/api/scheduler":
            return self._send_json({"scheduler": get_scheduler_status()})
        if path == "/api/config":
            return self._send_json({
                "ips": load_yaml(IPS_PATH),
                "workflow": load_yaml(WF_PATH),
                "universe_count": len(SECURITY_MASTER),
                "nifty500_count": len(NIFTY500_TICKERS),
                "sectors": sorted({r.sector for r in SECURITY_MASTER.values() if r.sector}),
                "backtest": load_trained_model(),
                "nse_mcp": _load_mcp_config(),
                "llm_status": get_llm_status(),
                "scheduler": get_scheduler_status(),
            })

        if path == "/" or path == "":
            file_path = WEB_DIR / "index.html"
        else:
            file_path = (WEB_DIR / path.lstrip("/")).resolve()
            if not str(file_path).startswith(str(WEB_DIR.resolve())) or not file_path.exists():
                file_path = WEB_DIR / "index.html"

        mime_type, _ = mimetypes.guess_type(str(file_path))
        content = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", f"{mime_type or 'text/html'}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        path = (qs.get("__path") or [parsed.path])[0]
        if path == "/api/voice/incoming":
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8", errors="ignore") if length else ""
            params = parse_qs(raw)
            speech = (params.get("SpeechResult") or [""])[0]
            twiml = handle_inbound_speech_twiml(speech).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(twiml)))
            self.end_headers()
            self.wfile.write(twiml)
            return

        try:
            body = self._read_json()
            if path == "/api/runs":
                ticker = str(body.get("ticker", "^NSEI")).upper()
                as_of = body.get("as_of") or None
                auto_approve = bool(body.get("auto_approve_paper", False))
                settle_t1 = bool(body.get("settle_t1", False))
                packet = execute_pipeline_for_api(
                    ticker=ticker,
                    as_of=as_of,
                    auto_approve_paper=auto_approve,
                    settle_t1=settle_t1,
                )
                return self._send_json({"run": packet.model_dump()}, status=201)

            if path == "/api/train":
                artifact = train_and_evaluate()
                return self._send_json({"backtest": artifact})

            if path == "/api/scout/scan":
                tickers = body.get("tickers")
                scope = str(body.get("scope", "quick"))
                sector = str(body.get("sector", ""))
                scout = scan_universe_and_watch(
                    tickers if isinstance(tickers, list) and tickers else None,
                    scope=scope,
                    sector=sector,
                )
                return self._send_json({"scout": scout})

            if path == "/api/scout/watch":
                ticker = str(body.get("ticker", "LT.NS")).strip().upper()
                if not ticker:
                    raise ValueError("Ticker is required")
                scout = watch_single_ticker(ticker)
                return self._send_json({"scout": scout})

            if path == "/api/scout/backtest":
                cost_bps = float(body.get("round_trip_cost_bps", 10.0))
                bt = run_scout_hit_rate_backtest(round_trip_cost_bps=cost_bps)
                return self._send_json({"scout_backtest": bt})

            if path == "/api/next-day/run":
                cost_bps = float(body.get("cost_bps", 10.0))
                from src.teams.train_next_day_5y import HF_CSV_PATH, run_5y_nifty500_harness_training
                if HF_CSV_PATH.exists():
                    nd = run_5y_nifty500_harness_training(cost_bps=cost_bps)
                else:
                    nd = run_two_year_self_learning_replay(cost_bps=cost_bps)
                return self._send_json({"next_day": nd})

            if path == "/api/scheduler/run":
                result = run_post_market_refresh(trigger="MANUAL_UI")
                return self._send_json(result)

            if path == "/api/email/report":
                recipient = str(body.get("recipient", "marketaigodson@gmail.com")).strip() or "marketaigodson@gmail.com"
                res = generate_daily_report(recipient=recipient)
                md_body = Path(res["md_path"]).read_text(encoding="utf-8") if Path(res["md_path"]).exists() else ""
                return self._send_json({"report": res, "markdown": md_body})

            if path == "/api/chat/send":
                res = send_war_room_message(
                    user_text=str(body.get("message", "")),
                    selected_team=str(body.get("team", "all")),
                )
                return self._send_json(res)

            if path == "/api/chat/clear":
                return self._send_json(clear_war_room_chat())

            if path == "/api/voice/call":
                res = place_outbound_call(custom_message=str(body.get("message", "")))
                return self._send_json(res)

            if path == "/api/voice-studio/config":
                updated = save_voice_agent_config(body.get("config") or body)
                return self._send_json({"config": updated})

            if path == "/api/voice-studio/turn":
                res = process_voice_turn(
                    user_text=str(body.get("text", "")),
                    team=body.get("team") or None,
                )
                return self._send_json(res)

            if path == "/api/voice-studio/call-log":
                entry = save_completed_call_log(
                    turns=list(body.get("turns") or []),
                    duration_sec=int(body.get("duration_sec", 0)),
                    avg_think_ms=int(body.get("avg_think_ms", 0)),
                    channel=str(body.get("channel", "webcall_free")),
                )
                return self._send_json({"log": entry})

            if path == "/api/gate/decision":
                updated = update_gate_decision(
                    run_id=str(body["run_id"]),
                    action=str(body["action"]),
                    final_qty=body.get("final_qty"),
                    notes=str(body.get("notes", "")),
                    officer=str(body.get("officer", "Designated Portfolio Officer")),
                )
                return self._send_json({"run": updated})

            if path == "/api/reconcile":
                result = reconcile_run(
                    run_id=str(body["run_id"]),
                    settle_t1=bool(body.get("settle_t1", True)),
                )
                return self._send_json(result)

            return self._send_json({"error": "Not found"}, status=404)
        except Exception as exc:
            return self._send_json({"error": str(exc)}, status=400)


def main(port: int = 8050) -> None:
    seed_real_runs()
    start_background_scheduler()
    server = ThreadingHTTPServer(("127.0.0.1", port), AegisHandler)
    print(f"Aegis Quant (Real Data + 4PM IST Scheduler) running at http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()
