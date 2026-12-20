from __future__ import annotations

from typing import Any
from src.schemas.models import ComplianceCheck, TradeProposal


def run_pre_trade_compliance(
    proposal: TradeProposal,
    nav_usd: float,
    cash_usd: float,
    current_position_value_usd: float,
    ips: dict[str, Any],
) -> ComplianceCheck:
    """Deterministic pre-trade compliance firewall. Hard BLOCK cannot be overridden by LLMs."""
    limits = ips.get("limits", {})
    max_single_pct = float(limits.get("max_single_position_pct", 0.20))
    max_order_pct = float(limits.get("max_order_pct_of_nav", 0.15))
    min_cash_pct = float(limits.get("min_cash_buffer_pct", 0.05))
    restricted = {t.upper() for t in limits.get("restricted_tickers", [])}

    rules_checked = [
        "RESTRICTED_LIST",
        "MAX_ORDER_PCT_OF_NAV",
        "MAX_SINGLE_POSITION_PCT",
        "MIN_CASH_BUFFER_PCT",
    ]
    breaches: list[str] = []
    warnings: list[str] = []

    if proposal.side == "HOLD" or proposal.quantity == 0:
        return ComplianceCheck(status="PASS", rules_checked=rules_checked)

    if proposal.ticker.upper() in restricted:
        breaches.append(f"{proposal.ticker} is on the restricted list.")

    order_pct = proposal.notional_usd / nav_usd if nav_usd > 0 else 1.0
    if order_pct > max_order_pct:
        breaches.append(
            f"Order notional {order_pct:.1%} exceeds max order cap {max_order_pct:.1%}."
        )

    if proposal.side == "BUY":
        projected_pos_pct = (current_position_value_usd + proposal.notional_usd) / nav_usd
        if projected_pos_pct > max_single_pct:
            breaches.append(
                f"Projected position {projected_pos_pct:.1%} exceeds single-name cap {max_single_pct:.1%}."
            )
        projected_cash_pct = (cash_usd - proposal.notional_usd) / nav_usd
        if projected_cash_pct < min_cash_pct:
            breaches.append(
                f"Projected cash {projected_cash_pct:.1%} falls below minimum buffer {min_cash_pct:.1%}."
            )
        elif projected_cash_pct < min_cash_pct + 0.03:
            warnings.append(f"Cash buffer getting tight ({projected_cash_pct:.1%}).")

    status = "BLOCK" if breaches else ("WARN" if warnings else "PASS")
    return ComplianceCheck(
        status=status,
        rules_checked=rules_checked,
        breaches=breaches,
        warnings=warnings,
    )
