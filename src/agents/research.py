from __future__ import annotations

from src.schemas.models import AnalystReport, DebateTurn, MarketSnapshot, ResearchBrief


def run_dialectical_research(
    snapshot: MarketSnapshot,
    reports: list[AnalystReport],
    rounds: int = 2,
) -> ResearchBrief:
    """Runs bounded Bull vs. Bear debate and synthesizes via the Research Manager."""
    bullish_domains = [r.domain for r in reports if r.stance == "bullish"]
    bearish_domains = [r.domain for r in reports if r.stance == "bearish"]

    turns: list[DebateTurn] = []
    last_bull = None
    last_bear = None

    for r in range(1, max(1, rounds) + 1):
        if r == 1:
            bull_arg = (
                f"Round 1 Bull thesis for {snapshot.ticker}: "
                f"{len(bullish_domains)}/4 analysts bullish ({', '.join(bullish_domains) or 'none'}). "
                f"Trailing 1Y return is {snapshot.revenue_growth_yoy:+.2%}, RSI(14)={snapshot.rsi_14:.1f}, "
                f"and mood score is {snapshot.sentiment_score:+.2f}."
            )
            bear_arg = (
                f"Round 1 Bear thesis for {snapshot.ticker}: "
                f"Annualized volatility is {snapshot.annualized_volatility:.1%} with MACD={snapshot.macd_signal.upper()} "
                f"and {len(bearish_domains)}/4 analysts bearish ({', '.join(bearish_domains) or 'none'})."
            )
        else:
            roc_txt = f"{(snapshot.roc_20d or 0.0):+.2%}"
            bull_arg = (
                f"Round {r} Bull rebuttal: 20-day momentum sits at {roc_txt} vs SMA50 {snapshot.sma_50:,.2f}; "
                f"holding risk-capped exposure participates if trend confirms above SMA20 ({snapshot.sma_20:,.2f})."
            )
            bear_arg = (
                f"Round {r} Bear rebuttal: "
                + (
                    f"Valuation P/E of {snapshot.pe_ratio:.1f}x leaves thin margin of safety during vol spikes."
                    if snapshot.pe_ratio > 0
                    else f"Index pullback risk remains elevated when MACD is {snapshot.macd_signal} and vol is {snapshot.annualized_volatility:.1%}."
                )
            )
        turns.append(DebateTurn(round_num=r, side="bull", argument=bull_arg, rebuttal_to=last_bear))
        last_bull = bull_arg
        turns.append(DebateTurn(round_num=r, side="bear", argument=bear_arg, rebuttal_to=last_bull))
        last_bear = bear_arg

    score = len(bullish_domains) - len(bearish_domains)
    if score >= 2:
        bias = "bullish"
        conviction = min(0.85, 0.55 + 0.08 * score)
    elif score <= -2:
        bias = "bearish"
        conviction = min(0.85, 0.55 + 0.08 * abs(score))
    else:
        bias = "neutral"
        conviction = 0.50

    return ResearchBrief(
        ticker=snapshot.ticker,
        as_of=snapshot.as_of,
        bias=bias,
        conviction=round(conviction, 2),
        synthesis=(
            f"Research Manager synthesis after {max(1, rounds)} debate rounds: "
            f"bias={bias.upper()} (conviction {conviction:.2f}). "
            f"Bullish signals from {bullish_domains or ['none']}; bearish signals from {bearish_domains or ['none']}."
        ),
        upside_catalysts=[
            f"1Y trailing return: {snapshot.revenue_growth_yoy:+.2%}",
            f"20D momentum: {(snapshot.roc_20d or 0.0):+.2%}",
            f"Momentum mood: {snapshot.sentiment_score:+.2f}",
        ],
        downside_risks=[
            f"Annualized volatility: {snapshot.annualized_volatility:.1%}",
            f"MACD signal: {snapshot.macd_signal.upper()} | RSI(14): {snapshot.rsi_14:.1f}",
        ],
        debate_turns=turns,
    )
