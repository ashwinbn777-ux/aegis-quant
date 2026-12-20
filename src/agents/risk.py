from __future__ import annotations

from src.schemas.models import (
    MarketSnapshot,
    RiskDeliberation,
    RiskOpinion,
    TradeProposal,
)


def run_risk_team(
    snapshot: MarketSnapshot,
    proposal: TradeProposal,
    nav_usd: float,
    max_order_pct: float = 0.15,
) -> RiskDeliberation:
    """Three-persona risk deliberation team: Aggressive, Neutral, Conservative."""
    if proposal.side == "HOLD" or proposal.quantity == 0:
        return RiskDeliberation(
            ticker=proposal.ticker,
            opinions=[
                RiskOpinion(
                    persona="aggressive",
                    recommendation="APPROVE",
                    suggested_max_qty=0,
                    rationale="No exposure added on HOLD.",
                ),
                RiskOpinion(
                    persona="neutral",
                    recommendation="APPROVE",
                    suggested_max_qty=0,
                    rationale="Neutral posture preserves capital.",
                ),
                RiskOpinion(
                    persona="conservative",
                    recommendation="APPROVE",
                    suggested_max_qty=0,
                    rationale="Zero incremental drawdown risk.",
                ),
            ],
            consensus_max_qty=0,
            summary="All three risk personas approve HOLD posture.",
        )

    max_qty_cap = int((nav_usd * max_order_pct) // snapshot.price)
    vol_high = snapshot.annualized_volatility > 0.25

    agg_qty = min(proposal.quantity, max_qty_cap)
    neu_qty = min(proposal.quantity, int(max_qty_cap * (0.85 if vol_high else 1.0)))
    con_qty = min(proposal.quantity, int(max_qty_cap * (0.55 if vol_high else 0.75)))

    opinions = [
        RiskOpinion(
            persona="aggressive",
            recommendation="APPROVE" if agg_qty == proposal.quantity else "TRIM",
            suggested_max_qty=agg_qty,
            rationale="Supports capturing conviction upside within hard NAV order cap.",
        ),
        RiskOpinion(
            persona="neutral",
            recommendation="APPROVE" if neu_qty == proposal.quantity else "TRIM",
            suggested_max_qty=neu_qty,
            rationale=(
                f"Volatility={snapshot.annualized_volatility:.1%}; balances upside with drawdown control."
            ),
        ),
        RiskOpinion(
            persona="conservative",
            recommendation="TRIM" if con_qty < proposal.quantity else "APPROVE",
            suggested_max_qty=con_qty,
            rationale=(
                f"Caps position tighter due to {'elevated' if vol_high else 'moderate'} volatility "
                f"({snapshot.annualized_volatility:.1%})."
            ),
        ),
    ]

    # Median of the three persona limits keeps consensus balanced
    sorted_caps = sorted(o.suggested_max_qty for o in opinions)
    consensus_max = sorted_caps[1]

    return RiskDeliberation(
        ticker=proposal.ticker,
        opinions=opinions,
        consensus_max_qty=consensus_max,
        summary=(
            f"Risk consensus max qty={consensus_max} shares "
            f"(aggressive={agg_qty}, neutral={neu_qty}, conservative={con_qty})."
        ),
    )
