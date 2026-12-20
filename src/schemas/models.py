from __future__ import annotations

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field


AnalystDomain = Literal["fundamental", "sentiment", "news", "technical"]
TradeSide = Literal["BUY", "SELL", "HOLD"]
ComplianceStatus = Literal["PASS", "WARN", "BLOCK"]
RiskPersona = Literal["aggressive", "neutral", "conservative"]
GateStatus = Literal["PENDING_HUMAN_GATE", "APPROVED", "REJECTED"]


class SecurityMasterRecord(BaseModel):
    ticker: str
    name: str
    exchange: str
    currency: str = "USD"
    sector: str
    liquidity_bucket: Literal["HIGHLY_LIQUID", "MODERATELY_LIQUID", "LESS_LIQUID", "ILLIQUID"] = "HIGHLY_LIQUID"


class MarketSnapshot(BaseModel):
    """Immutable point-in-time market feed enforcing zero look-ahead bias."""
    ticker: str
    as_of: str
    price: float
    prev_close: float
    pe_ratio: float
    revenue_growth_yoy: float
    profit_margin: float
    rsi_14: float
    sma_20: float
    sma_50: float
    macd_signal: Literal["bullish", "bearish", "neutral"]
    annualized_volatility: float
    sentiment_score: float = Field(ge=-1.0, le=1.0)
    news_headlines: list[str]
    macro_note: str
    currency: str = "INR"
    data_source: str = "NSE_CSV"
    turnover_cr: float | None = None
    volume_ratio: float | None = None
    roc_20d: float | None = None
    timestamp_verified: bool = True


class AnalystReport(BaseModel):
    domain: AnalystDomain
    ticker: str
    as_of: str
    stance: Literal["bullish", "bearish", "neutral"]
    confidence: float = Field(ge=0.0, le=1.0)
    summary: str
    key_signals: list[str]


class DebateTurn(BaseModel):
    round_num: int
    side: Literal["bull", "bear"]
    argument: str
    rebuttal_to: str | None = None


class ResearchBrief(BaseModel):
    ticker: str
    as_of: str
    bias: Literal["bullish", "bearish", "neutral"]
    conviction: float = Field(ge=0.0, le=1.0)
    synthesis: str
    upside_catalysts: list[str]
    downside_risks: list[str]
    debate_turns: list[DebateTurn]


class TradeProposal(BaseModel):
    ticker: str
    as_of: str
    side: TradeSide
    quantity: int = Field(ge=0)
    estimated_price: float
    notional_usd: float
    target_price: float | None = None
    stop_loss: float | None = None
    horizon_days: int = 20
    rationale: str


class RiskOpinion(BaseModel):
    persona: RiskPersona
    recommendation: Literal["APPROVE", "TRIM", "REJECT"]
    suggested_max_qty: int = Field(ge=0)
    rationale: str


class RiskDeliberation(BaseModel):
    ticker: str
    opinions: list[RiskOpinion]
    consensus_max_qty: int = Field(ge=0)
    summary: str


class ComplianceCheck(BaseModel):
    status: ComplianceStatus
    rules_checked: list[str]
    breaches: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class AllocationDecision(BaseModel):
    ticker: str
    as_of: str
    final_side: TradeSide
    final_quantity: int = Field(ge=0)
    estimated_notional_usd: float
    status: GateStatus = "PENDING_HUMAN_GATE"
    rationale: str


class ExecutionRelease(BaseModel):
    decision: AllocationDecision
    approved_by: str
    approved_at: str
    notes: str = ""
    is_live_order: bool = False


class ReconBreak(BaseModel):
    category: Literal[
        "SETTLEMENT_FAIL",
        "BOOKING_ERROR",
        "CORPORATE_ACTION_GAP",
        "PRICING_FX_DIFFERENCE",
    ]
    ticker: str
    description: str
    difference: float


class AuditPacket(BaseModel):
    run_id: str
    created_at: str
    ticker: str
    as_of: str
    snapshot: MarketSnapshot
    analyst_reports: list[AnalystReport]
    research_brief: ResearchBrief
    trade_proposal: TradeProposal
    risk_deliberation: RiskDeliberation
    compliance_check: ComplianceCheck
    allocation_decision: AllocationDecision
    human_release: ExecutionRelease
    recon_breaks: list[ReconBreak] = Field(default_factory=list)
