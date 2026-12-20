from __future__ import annotations

from src.schemas.models import (
    AllocationDecision,
    ComplianceCheck,
    MarketSnapshot,
    ResearchBrief,
    RiskDeliberation,
    TradeProposal,
)


def run_trader_agent(
    snapshot: MarketSnapshot,
    brief: ResearchBrief,
    nav_usd: float,
    max_order_pct: float = 0.15,
) -> TradeProposal:
    """Proposes entry/exit timing and sizing based on the Research Manager's brief."""
    if brief.bias == "bullish" and brief.conviction >= 0.60:
        side = "BUY"
        target_notional = nav_usd * min(max_order_pct, 0.08 + 0.08 * brief.conviction)
        qty = max(1, int(target_notional // snapshot.price))
        stop_loss = round(snapshot.price * 0.94, 2)
        target_price = round(snapshot.price * 1.12, 2)
    elif brief.bias == "bearish" and brief.conviction >= 0.60:
        side = "SELL"
        qty = max(1, int((nav_usd * 0.05) // snapshot.price))
        stop_loss = round(snapshot.price * 1.06, 2)
        target_price = round(snapshot.price * 0.90, 2)
    else:
        side = "HOLD"
        qty = 0
        stop_loss = None
        target_price = None

    return TradeProposal(
        ticker=snapshot.ticker,
        as_of=snapshot.as_of,
        side=side,
        quantity=qty,
        estimated_price=snapshot.price,
        notional_usd=round(qty * snapshot.price, 2),
        target_price=target_price,
        stop_loss=stop_loss,
        rationale=f"Derived from {brief.bias.upper()} brief (conviction {brief.conviction:.2f}).",
    )


def run_fund_manager_agent(
    proposal: TradeProposal,
    risk: RiskDeliberation,
    compliance: ComplianceCheck,
) -> AllocationDecision:
    """Terminal AI decision node: produces a proposed allocation routed to the Human Fiduciary Gate."""
    if compliance.status == "BLOCK":
        return AllocationDecision(
            ticker=proposal.ticker,
            as_of=proposal.as_of,
            final_side="HOLD",
            final_quantity=0,
            estimated_notional_usd=0.0,
            status="PENDING_HUMAN_GATE",
            rationale=f"Blocked by Pre-Trade Compliance: {'; '.join(compliance.breaches)}",
        )

    final_qty = min(proposal.quantity, risk.consensus_max_qty) if proposal.side != "HOLD" else 0
    final_side = proposal.side if final_qty > 0 else "HOLD"
    notional = round(final_qty * proposal.estimated_price, 2)

    return AllocationDecision(
        ticker=proposal.ticker,
        as_of=proposal.as_of,
        final_side=final_side,
        final_quantity=final_qty,
        estimated_notional_usd=notional,
        status="PENDING_HUMAN_GATE",
        rationale=(
            f"Proposed {final_side} {final_qty} {proposal.ticker} (${notional:,.2f}) after "
            f"Risk consensus cap ({risk.consensus_max_qty}) and Compliance status ({compliance.status}). "
            "Routed to Human Fiduciary Gate."
        ),
    )
