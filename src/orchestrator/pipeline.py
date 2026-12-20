from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import uuid
import yaml

from src.agents.analysts import run_parallel_analysts
from src.agents.research import run_dialectical_research
from src.agents.risk import run_risk_team
from src.agents.trading import run_fund_manager_agent, run_trader_agent
from src.books.ledger import ThreeBookLedger
from src.controls.compliance import run_pre_trade_compliance
from src.data.market_data import fetch_point_in_time_snapshot
from src.human_gate.gate import human_fiduciary_gate
from src.schemas.models import AuditPacket


def load_yaml(path: str | Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def run_daily_workflow(
    ticker: str,
    as_of: str | None = None,
    ips_path: str | Path = "configs/ips_default.yaml",
    workflow_path: str | Path = "configs/workflow_config.yaml",
    auto_approve_paper: bool = False,
    settle_t1: bool = False,
) -> AuditPacket:
    """Executes the full end-to-end multi-agent portfolio workflow with audit logging."""
    ips = load_yaml(ips_path)
    wf = load_yaml(workflow_path)
    debate_rounds = int(wf.get("orchestrator", {}).get("debate_rounds", 2))
    runs_dir = Path(wf.get("paths", {}).get("runs_dir", "runs"))
    starting_cash = float(ips.get("mandate", {}).get("starting_cash", 100000.0))
    max_order_pct = float(ips.get("limits", {}).get("max_order_pct_of_nav", 0.15))
    named_officer = str(ips.get("governance", {}).get("named_fiduciary_role", "Designated Portfolio Officer"))

    ledger = ThreeBookLedger(starting_cash=starting_cash)

    # 1. Point-in-time market data ingestion
    snapshot = fetch_point_in_time_snapshot(ticker, as_of=as_of)
    nav_usd = ledger.ibor.total_nav({snapshot.ticker: snapshot.price})
    current_pos_val = ledger.ibor.position_value(snapshot.ticker, snapshot.price)

    # 2. Four parallel analyst agents
    reports = run_parallel_analysts(snapshot)

    # 3. Dialectical Bull vs. Bear debate & Research Manager synthesis
    brief = run_dialectical_research(snapshot, reports, rounds=debate_rounds)

    # 4. Trader Agent sizing proposal
    proposal = run_trader_agent(snapshot, brief, nav_usd=nav_usd, max_order_pct=max_order_pct)

    # 5. Mandatory segregation firewall: 3-persona Risk Team + deterministic Compliance
    risk = run_risk_team(snapshot, proposal, nav_usd=nav_usd, max_order_pct=max_order_pct)
    compliance = run_pre_trade_compliance(
        proposal=proposal,
        nav_usd=nav_usd,
        cash_usd=ledger.ibor.cash_usd,
        current_position_value_usd=current_pos_val,
        ips=ips,
    )

    # 6. Fund Manager Agent (terminal AI node)
    decision = run_fund_manager_agent(proposal, risk, compliance)

    # 7. Non-delegable Human Fiduciary Gate
    release = human_fiduciary_gate(
        decision,
        named_officer=named_officer,
        auto_approve_paper=auto_approve_paper,
    )

    # 8. Update IBOR (and ABOR if T+1 settled) + run reconciliation check
    ledger.record_execution(release, settle_now=settle_t1)
    recon_breaks = ledger.reconcile_ibor_abor({snapshot.ticker: snapshot.price})

    run_id = f"{snapshot.ticker}_{snapshot.as_of}_{uuid.uuid4().hex[:6]}"
    packet = AuditPacket(
        run_id=run_id,
        created_at=datetime.now(timezone.utc).isoformat(),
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

    runs_dir.mkdir(parents=True, exist_ok=True)
    out_file = runs_dir / f"{run_id}.json"
    out_file.write_text(packet.model_dump_json(indent=2), encoding="utf-8")
    return packet
