from __future__ import annotations

from dataclasses import dataclass, field
from src.schemas.models import ExecutionRelease, ReconBreak


@dataclass
class BookOfRecord:
    name: str
    cash_usd: float
    positions: dict[str, int] = field(default_factory=dict)

    def position_value(self, ticker: str, price: float) -> float:
        return self.positions.get(ticker.upper(), 0) * price

    def total_nav(self, prices: dict[str, float]) -> float:
        return self.cash_usd + sum(
            qty * prices.get(sym, 0.0) for sym, qty in self.positions.items()
        )


class ThreeBookLedger:
    """Simplified Three-Book Architecture (IBOR, ABOR, PBOR) + Intraday T+1 Recon."""

    def __init__(self, starting_cash: float = 100000.0) -> None:
        self.ibor = BookOfRecord("IBOR", cash_usd=starting_cash)
        self.abor = BookOfRecord("ABOR", cash_usd=starting_cash)
        self.pbor_returns: list[float] = []

    def record_execution(self, release: ExecutionRelease, settle_now: bool = False) -> None:
        """IBOR updates immediately on execution; ABOR updates upon T+1 settlement."""
        d = release.decision
        if release.decision.status != "APPROVED" or d.final_side == "HOLD" or d.final_quantity == 0:
            return

        sym = d.ticker.upper()
        notional = d.estimated_notional_usd
        qty_delta = d.final_quantity if d.final_side == "BUY" else -d.final_quantity
        cash_delta = -notional if d.final_side == "BUY" else notional

        self.ibor.positions[sym] = self.ibor.positions.get(sym, 0) + qty_delta
        self.ibor.cash_usd = round(self.ibor.cash_usd + cash_delta, 2)

        if settle_now:
            self.abor.positions[sym] = self.abor.positions.get(sym, 0) + qty_delta
            self.abor.cash_usd = round(self.abor.cash_usd + cash_delta, 2)

    def reconcile_ibor_abor(self, prices: dict[str, float]) -> list[ReconBreak]:
        """Detects settlement-window gaps and booking differences between IBOR and ABOR."""
        breaks: list[ReconBreak] = []
        cash_diff = round(self.ibor.cash_usd - self.abor.cash_usd, 2)
        if abs(cash_diff) > 0.01:
            breaks.append(
                ReconBreak(
                    category="SETTLEMENT_FAIL",
                    ticker="CASH",
                    description=f"Pending T+1 cash settlement gap: IBOR=${self.ibor.cash_usd:,.2f} vs ABOR=${self.abor.cash_usd:,.2f}.",
                    difference=cash_diff,
                )
            )

        all_tickers = set(self.ibor.positions) | set(self.abor.positions)
        for sym in sorted(all_tickers):
            iq = self.ibor.positions.get(sym, 0)
            aq = self.abor.positions.get(sym, 0)
            if iq != aq:
                breaks.append(
                    ReconBreak(
                        category="BOOKING_ERROR",
                        ticker=sym,
                        description=f"Position mismatch pending T+1 settlement: IBOR={iq} vs ABOR={aq}.",
                        difference=float(iq - aq),
                    )
                )
        return breaks
