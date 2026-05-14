"""
core/analyzer.py
================
Pulls OHLCV data and computes technical indicators for each ticker.
Returns a scored TradeProposal per ticker that meets signal thresholds.
"""

import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

import pandas as pd
import numpy as np

from config import (
    WATCHLIST, RSI_OVERSOLD, RSI_OVERBOUGHT,
    BB_WINDOW, BB_STD, MA_SHORT, MA_LONG,
    VOLUME_SPIKE_X, MIN_SCORE_TO_TRADE,
    STOP_LOSS_PCT, TAKE_PROFIT_PCT,
)

logger = logging.getLogger(__name__)


@dataclass
class TradeProposal:
    ticker:        str
    direction:     str          # "BUY" | "SELL"
    score:         float        # 0–100 composite signal score
    rationale:     str          # human-readable reason string
    entry_price:   float        # last close used as reference
    stop_loss:     float
    take_profit:   float
    indicators:    dict = field(default_factory=dict)
    llm_context:   str = ""
    created_at:    datetime = field(default_factory=datetime.now)
    approved:      Optional[bool] = None
    order_id:      Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "ticker":      self.ticker,
            "direction":   self.direction,
            "score":       round(self.score, 1),
            "rationale":   self.rationale,
            "entry_price": self.entry_price,
            "stop_loss":   round(self.stop_loss, 2),
            "take_profit": round(self.take_profit, 2),
            "indicators":  {k: round(v, 4) if isinstance(v, float) else v
                            for k, v in self.indicators.items()},
            "llm_context": self.llm_context,
            "created_at":  self.created_at.isoformat(),
        }


class TechnicalAnalyzer:
    """
    Computes RSI, MACD, Bollinger Bands, moving averages, and volume signals.
    Returns scored TradeProposals for tickers that pass the minimum score gate.
    """

    def __init__(self, broker_client):
        self.broker = broker_client

    # ── Public API ─────────────────────────────────────────────────────────────

    def run(self, tickers: list[str] = None) -> list[TradeProposal]:
        """Analyze all tickers and return proposals sorted by score."""
        tickers = tickers or WATCHLIST
        proposals = []

        for ticker in tickers:
            try:
                df = self._fetch_ohlcv(ticker)
                if df is None or len(df) < MA_LONG + 10:
                    logger.warning(f"{ticker}: insufficient history, skipping")
                    continue

                proposal = self._analyze(ticker, df)
                if proposal and proposal.score >= MIN_SCORE_TO_TRADE:
                    proposals.append(proposal)
                    logger.info(f"{ticker}: score={proposal.score:.1f} dir={proposal.direction}")
                else:
                    logger.debug(f"{ticker}: score below threshold, skipped")

            except Exception as e:
                logger.error(f"{ticker}: analysis error — {e}", exc_info=True)

        proposals.sort(key=lambda p: p.score, reverse=True)
        logger.info(f"Analysis complete: {len(proposals)} proposals generated")
        return proposals

    # ── Private helpers ────────────────────────────────────────────────────────

    def _fetch_ohlcv(self, ticker: str) -> Optional[pd.DataFrame]:
        """Fetch ~90 days of daily bars from Alpaca."""
        try:
            from alpaca.data.historical import StockHistoricalDataClient
            from alpaca.data.requests import StockBarsRequest
            from alpaca.data.timeframe import TimeFrame

            client = self.broker.data_client
            end   = datetime.now()
            start = end - timedelta(days=120)

            req = StockBarsRequest(
                symbol_or_symbols=ticker,
                timeframe=TimeFrame.Day,
                start=start,
                end=end,
            )
            bars = client.get_stock_bars(req).df
            if bars.empty:
                return None

            # Flatten multi-index if present
            if isinstance(bars.index, pd.MultiIndex):
                bars = bars.xs(ticker, level="symbol")

            bars = bars.rename(columns=str.lower)
            bars.index = pd.to_datetime(bars.index)
            return bars.sort_index()

        except Exception as e:
            logger.error(f"{ticker}: data fetch failed — {e}")
            return None

    def _analyze(self, ticker: str, df: pd.DataFrame) -> Optional[TradeProposal]:
        """Compute all indicators and build a scored proposal."""
        close  = df["close"]
        high   = df["high"]
        low    = df["low"]
        volume = df["volume"]

        indicators = {}

        # ── RSI ────────────────────────────────────────────────────────────────
        rsi = self._rsi(close, 14)
        indicators["rsi"] = float(rsi.iloc[-1])

        # ── MACD ───────────────────────────────────────────────────────────────
        macd_line, signal_line, macd_hist = self._macd(close)
        indicators["macd"]        = float(macd_line.iloc[-1])
        indicators["macd_signal"] = float(signal_line.iloc[-1])
        indicators["macd_hist"]   = float(macd_hist.iloc[-1])

        # ── Bollinger Bands ────────────────────────────────────────────────────
        bb_upper, bb_mid, bb_lower = self._bollinger(close)
        last_close = float(close.iloc[-1])
        bb_pct = (last_close - float(bb_lower.iloc[-1])) / (
            float(bb_upper.iloc[-1]) - float(bb_lower.iloc[-1]) + 1e-9
        )
        indicators["bb_pct"]    = bb_pct
        indicators["bb_upper"]  = float(bb_upper.iloc[-1])
        indicators["bb_lower"]  = float(bb_lower.iloc[-1])

        # ── Moving Averages ────────────────────────────────────────────────────
        ma_short = close.rolling(MA_SHORT).mean()
        ma_long  = close.rolling(MA_LONG).mean()
        indicators["ma_short"] = float(ma_short.iloc[-1])
        indicators["ma_long"]  = float(ma_long.iloc[-1])
        indicators["ma_cross"] = float(ma_short.iloc[-1]) - float(ma_long.iloc[-1])

        # ── Volume ────────────────────────────────────────────────────────────
        vol_avg = float(volume.rolling(20).mean().iloc[-1])
        vol_now = float(volume.iloc[-1])
        indicators["volume_ratio"] = vol_now / (vol_avg + 1)

        # ── Score & direction ─────────────────────────────────────────────────
        bull_score, bear_score = 0.0, 0.0

        # RSI signals (30 pts max)
        rsi_val = indicators["rsi"]
        if rsi_val <= RSI_OVERSOLD:
            bull_score += 30
        elif rsi_val >= RSI_OVERBOUGHT:
            bear_score += 30
        elif rsi_val < 45:
            bull_score += 10
        elif rsi_val > 55:
            bear_score += 10

        # MACD signals (25 pts max)
        if indicators["macd_hist"] > 0 and macd_hist.iloc[-2] <= 0:
            bull_score += 25   # bullish crossover
        elif indicators["macd_hist"] < 0 and macd_hist.iloc[-2] >= 0:
            bear_score += 25   # bearish crossover
        elif indicators["macd_hist"] > 0:
            bull_score += 10
        else:
            bear_score += 10

        # Bollinger Band signals (20 pts max)
        if bb_pct < 0.1:
            bull_score += 20   # near lower band — oversold
        elif bb_pct > 0.9:
            bear_score += 20   # near upper band — overbought
        elif bb_pct < 0.4:
            bull_score += 8
        elif bb_pct > 0.6:
            bear_score += 8

        # Moving average signals (15 pts max)
        if indicators["ma_cross"] > 0:
            bull_score += 15
        else:
            bear_score += 15

        # Volume confirmation (10 pts max)
        vol_boost = min(10, (indicators["volume_ratio"] - 1) * 10)
        if vol_boost > 0:
            if bull_score >= bear_score:
                bull_score += vol_boost
            else:
                bear_score += vol_boost

        # Determine direction
        if bull_score >= bear_score:
            direction = "BUY"
            score = bull_score
        else:
            direction = "SELL"
            score = bear_score

        score = min(100.0, score)

        # Build rationale string
        rationale_parts = []
        if rsi_val <= RSI_OVERSOLD:
            rationale_parts.append(f"RSI oversold ({rsi_val:.1f})")
        elif rsi_val >= RSI_OVERBOUGHT:
            rationale_parts.append(f"RSI overbought ({rsi_val:.1f})")
        else:
            rationale_parts.append(f"RSI neutral ({rsi_val:.1f})")

        hist = indicators["macd_hist"]
        prev_hist = float(macd_hist.iloc[-2])
        if hist > 0 and prev_hist <= 0:
            rationale_parts.append("MACD bullish crossover")
        elif hist < 0 and prev_hist >= 0:
            rationale_parts.append("MACD bearish crossover")
        else:
            rationale_parts.append(f"MACD {'positive' if hist > 0 else 'negative'} momentum")

        if bb_pct < 0.1:
            rationale_parts.append("price near lower Bollinger Band")
        elif bb_pct > 0.9:
            rationale_parts.append("price near upper Bollinger Band")

        if indicators["ma_cross"] > 0:
            rationale_parts.append(f"MA{MA_SHORT} above MA{MA_LONG} (uptrend)")
        else:
            rationale_parts.append(f"MA{MA_SHORT} below MA{MA_LONG} (downtrend)")

        if indicators["volume_ratio"] >= VOLUME_SPIKE_X:
            rationale_parts.append(f"volume spike {indicators['volume_ratio']:.1f}×")

        rationale = "; ".join(rationale_parts) + f". Score: {score:.0f}/100."

        # Stop-loss and take-profit
        if direction == "BUY":
            stop_loss   = last_close * (1 - STOP_LOSS_PCT)
            take_profit = last_close * (1 + TAKE_PROFIT_PCT)
        else:
            stop_loss   = last_close * (1 + STOP_LOSS_PCT)
            take_profit = last_close * (1 - TAKE_PROFIT_PCT)

        return TradeProposal(
            ticker=ticker,
            direction=direction,
            score=score,
            rationale=rationale,
            entry_price=last_close,
            stop_loss=stop_loss,
            take_profit=take_profit,
            indicators=indicators,
        )

    # ── Indicator math ─────────────────────────────────────────────────────────

    @staticmethod
    def _rsi(series: pd.Series, period: int = 14) -> pd.Series:
        delta = series.diff()
        gain  = delta.clip(lower=0)
        loss  = -delta.clip(upper=0)
        avg_gain = gain.ewm(com=period - 1, min_periods=period).mean()
        avg_loss = loss.ewm(com=period - 1, min_periods=period).mean()
        rs  = avg_gain / (avg_loss + 1e-9)
        return 100 - (100 / (1 + rs))

    @staticmethod
    def _macd(series: pd.Series, fast=12, slow=26, signal=9):
        ema_fast   = series.ewm(span=fast,   adjust=False).mean()
        ema_slow   = series.ewm(span=slow,   adjust=False).mean()
        macd_line  = ema_fast - ema_slow
        signal_ln  = macd_line.ewm(span=signal, adjust=False).mean()
        histogram  = macd_line - signal_ln
        return macd_line, signal_ln, histogram

    @staticmethod
    def _bollinger(series: pd.Series, window=BB_WINDOW, std=BB_STD):
        mid   = series.rolling(window).mean()
        sigma = series.rolling(window).std()
        return mid + std * sigma, mid, mid - std * sigma
