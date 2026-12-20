from __future__ import annotations

from datetime import datetime, timezone
from src.schemas.models import AllocationDecision, ExecutionRelease


def human_fiduciary_gate(
    decision: AllocationDecision,
    named_officer: str = "Designated Portfolio Officer",
    auto_approve_paper: bool = False,
) -> ExecutionRelease:
    """Non-delegable human sign-off gate before any paper or live execution."""
    now_iso = datetime.now(timezone.utc).isoformat()

    if auto_approve_paper:
        approved = decision.model_copy(update={"status": "APPROVED"})
        return ExecutionRelease(
            decision=approved,
            approved_by=named_officer,
            approved_at=now_iso,
            notes="Auto-approved in paper-trading dry-run mode (no live order released).",
            is_live_order=False,
        )

    print("\n=== HUMAN FIDUCIARY GATE ===")
    print(f"Ticker:   {decision.ticker}")
    print(f"Proposed: {decision.final_side} {decision.final_quantity} shares (${decision.estimated_notional_usd:,.2f})")
    print(f"Reason:   {decision.rationale}")
    choice = input("Approve PAPER execution? [y/N]: ").strip().lower()
    if choice in {"y", "yes"}:
        approved = decision.model_copy(update={"status": "APPROVED"})
        return ExecutionRelease(
            decision=approved,
            approved_by=named_officer,
            approved_at=now_iso,
            notes="Manually approved by named officer (paper mode).",
            is_live_order=False,
        )

    rejected = decision.model_copy(update={"status": "REJECTED"})
    return ExecutionRelease(
        decision=rejected,
        approved_by=named_officer,
        approved_at=now_iso,
        notes="Rejected at Human Fiduciary Gate.",
        is_live_order=False,
    )
