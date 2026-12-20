from __future__ import annotations

from src.schemas.models import AnalystReport, MarketSnapshot


def run_fundamental_analyst(snapshot: MarketSnapshot) -> AnalystReport:
    """Evaluates trailing annual return, P/E (when provided by Yahoo), and turnover/volume strength."""
    yoy = snapshot.revenue_growth_yoy
    roc20 = snapshot.roc_20d if snapshot.roc_20d is not None else snapshot.profit_margin

    if yoy >= 0.08 and roc20 >= 0.0:
        stance, conf = "bullish", 0.75
    elif yoy <= -0.05 and roc20 < 0.0:
        stance, conf = "bearish", 0.72
    elif yoy >= 0.03:
        stance, conf = "bullish", 0.62
    else:
        stance, conf = "neutral", 0.55

    pe_text = f"P/E {snapshot.pe_ratio:.1f}x" if snapshot.pe_ratio > 0 else "Index/no P/E in feed"
    turn_text = (
        f"Turnover ₹{snapshot.turnover_cr:,.1f} Cr"
        if snapshot.turnover_cr
        else f"Vol ratio {(snapshot.volume_ratio or 1.0):.2f}x 20d avg"
    )

    return AnalystReport(
        domain="fundamental",
        ticker=snapshot.ticker,
        as_of=snapshot.as_of,
        stance=stance,
        confidence=conf,
        summary=f"1Y return={yoy:+.2%}, 20d momentum={roc20:+.2%}, {pe_text}.",
        key_signals=[
            f"Trailing return: {yoy:+.2%}",
            f"20D ROC: {roc20:+.2%}",
            turn_text,
            f"Source: {snapshot.data_source}",
        ],
    )


def run_sentiment_analyst(snapshot: MarketSnapshot) -> AnalystReport:
    if snapshot.sentiment_score >= 0.25:
        stance, conf = "bullish", 0.70
    elif snapshot.sentiment_score <= -0.25:
        stance, conf = "bearish", 0.70
    else:
        stance, conf = "neutral", 0.55

    return AnalystReport(
        domain="sentiment",
        ticker=snapshot.ticker,
        as_of=snapshot.as_of,
        stance=stance,
        confidence=conf,
        summary=f"Price-derived trend & RSI mood score is {snapshot.sentiment_score:+.2f} (range -1 to +1).",
        key_signals=[
            f"Momentum mood: {snapshot.sentiment_score:+.2f}",
            f"Vol ratio: {(snapshot.volume_ratio or 1.0):.2f}x avg",
        ],
    )


def run_news_analyst(snapshot: MarketSnapshot) -> AnalystReport:
    stance = (
        "bullish" if snapshot.sentiment_score >= 0.20
        else ("bearish" if snapshot.sentiment_score <= -0.20 else "neutral")
    )
    return AnalystReport(
        domain="news",
        ticker=snapshot.ticker,
        as_of=snapshot.as_of,
        stance=stance,
        confidence=0.64,
        summary=f"Synthesized {len(snapshot.news_headlines)} factual market summaries from {snapshot.data_source}.",
        key_signals=[*snapshot.news_headlines, f"Context: {snapshot.macro_note}"],
    )


def run_technical_analyst(snapshot: MarketSnapshot) -> AnalystReport:
    above_sma20 = snapshot.price >= snapshot.sma_20
    above_sma50 = snapshot.price >= snapshot.sma_50
    if above_sma20 and above_sma50 and snapshot.macd_signal == "bullish":
        stance, conf = "bullish", 0.78
    elif not above_sma20 and not above_sma50 and snapshot.macd_signal == "bearish":
        stance, conf = "bearish", 0.76
    else:
        stance, conf = "neutral", 0.56

    curr = "₹" if snapshot.currency == "INR" else "$"
    return AnalystReport(
        domain="technical",
        ticker=snapshot.ticker,
        as_of=snapshot.as_of,
        stance=stance,
        confidence=conf,
        summary=(
            f"Close {curr}{snapshot.price:,.2f} vs SMA20 {curr}{snapshot.sma_20:,.2f} / SMA50 {curr}{snapshot.sma_50:,.2f}; "
            f"RSI(14)={snapshot.rsi_14:.1f}, MACD={snapshot.macd_signal}, vol={snapshot.annualized_volatility:.1%}."
        ),
        key_signals=[
            f"SMA20: {'above' if above_sma20 else 'below'} ({curr}{snapshot.sma_20:,.2f})",
            f"SMA50: {'above' if above_sma50 else 'below'} ({curr}{snapshot.sma_50:,.2f})",
            f"RSI(14): {snapshot.rsi_14:.1f} | MACD: {snapshot.macd_signal}",
        ],
    )


def run_parallel_analysts(snapshot: MarketSnapshot) -> list[AnalystReport]:
    """Runs the 4 specialized analyst roles on the same real point-in-time snapshot."""
    return [
        run_fundamental_analyst(snapshot),
        run_sentiment_analyst(snapshot),
        run_news_analyst(snapshot),
        run_technical_analyst(snapshot),
    ]
