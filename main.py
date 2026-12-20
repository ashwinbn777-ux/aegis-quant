from __future__ import annotations

import argparse
from src.orchestrator.pipeline import run_daily_workflow


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Stock Market Multi-Agent Portfolio Orchestrator"
    )
    parser.add_argument("--ticker", default="AAPL", help="Ticker symbol (e.g., AAPL, GOOGL, AMZN)")
    parser.add_argument("--as-of", default=None, help="Point-in-time cutoff date (YYYY-MM-DD)")
    parser.add_argument(
        "--auto-approve-paper",
        action="store_true",
        help="Auto-approve paper execution at the Human Fiduciary Gate (never live orders).",
    )
    parser.add_argument(
        "--settle-t1",
        action="store_true",
        help="Simulate immediate T+1 settlement so ABOR matches IBOR.",
    )
    args = parser.parse_args()

    packet = run_daily_workflow(
        ticker=args.ticker,
        as_of=args.as_of,
        auto_approve_paper=args.auto_approve_paper,
        settle_t1=args.settle_t1,
    )

    print(f"\nRun ID:     {packet.run_id}")
    print(f"Ticker:     {packet.ticker} (as_of {packet.as_of})")
    print(f"Bias:       {packet.research_brief.bias.upper()} (conviction {packet.research_brief.conviction:.2f})")
    print(f"Trader:     {packet.trade_proposal.side} {packet.trade_proposal.quantity} @ ${packet.trade_proposal.estimated_price:.2f}")
    print(f"Risk Cap:   {packet.risk_deliberation.consensus_max_qty} shares")
    print(f"Compliance: {packet.compliance_check.status}")
    print(f"Human Gate: {packet.human_release.decision.status} ({packet.human_release.approved_by})")
    print(f"Recon Breaks: {len(packet.recon_breaks)}")
    for b in packet.recon_breaks:
        print(f"  - [{b.category}] {b.ticker}: {b.description}")
    print(f"Audit JSON: runs/{packet.run_id}.json")


if __name__ == "__main__":
    main()
