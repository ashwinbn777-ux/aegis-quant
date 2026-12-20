from src.controls.compliance import run_pre_trade_compliance
from src.orchestrator.pipeline import run_daily_workflow
from src.schemas.models import TradeProposal


def test_compliance_blocks_restricted_ticker():
    proposal = TradeProposal(
        ticker="XYZ.NS",
        as_of="2026-12-18",
        side="BUY",
        quantity=10,
        estimated_price=100.0,
        notional_usd=1000.0,
        rationale="test",
    )
    ips = {"limits": {"restricted_tickers": ["XYZ.NS"], "max_order_pct_of_nav": 0.15}}
    check = run_pre_trade_compliance(
        proposal=proposal,
        nav_usd=1000000.0,
        cash_usd=1000000.0,
        current_position_value_usd=0.0,
        ips=ips,
    )
    assert check.status == "BLOCK"
    assert any("restricted" in b.lower() for b in check.breaches)


def test_real_nifty_workflow_and_t1_recon():
    packet = run_daily_workflow(
        ticker="^NSEI",
        auto_approve_paper=True,
        settle_t1=True,
    )
    assert packet.snapshot.data_source == "NSE_CSV (2024–2026)"
    assert packet.snapshot.currency == "INR"
    assert len(packet.recon_breaks) == 0
