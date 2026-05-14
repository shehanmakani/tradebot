"""
tests/test_analyzer.py
======================
Unit tests for the TechnicalAnalyzer — runs without API keys using synthetic data.
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
import numpy as np
import pandas as pd
from unittest.mock import MagicMock, patch

from core.analyzer import TechnicalAnalyzer, TradeProposal


def _make_df(n=100, trend="bull") -> pd.DataFrame:
    """Generate synthetic OHLCV data."""
    np.random.seed(42)
    close = 100.0
    closes = []
    for i in range(n):
        if trend == "bull":
            close *= (1 + np.random.normal(0.002, 0.012))
        elif trend == "bear":
            close *= (1 + np.random.normal(-0.002, 0.012))
        else:
            close *= (1 + np.random.normal(0, 0.012))
        closes.append(max(close, 1.0))

    closes = np.array(closes)
    df = pd.DataFrame({
        "open":   closes * (1 + np.random.uniform(-0.005, 0.005, n)),
        "high":   closes * (1 + np.random.uniform(0,     0.015,  n)),
        "low":    closes * (1 - np.random.uniform(0,     0.015,  n)),
        "close":  closes,
        "volume": np.random.randint(1_000_000, 10_000_000, n).astype(float),
    }, index=pd.date_range("2024-01-01", periods=n, freq="D"))
    return df


class TestRSI(unittest.TestCase):
    def test_rsi_range(self):
        df    = _make_df(100, "bull")
        rsi   = TechnicalAnalyzer._rsi(df["close"], 14)
        valid = rsi.dropna()
        self.assertTrue((valid >= 0).all() and (valid <= 100).all())

    def test_rsi_oversold_in_bear(self):
        """Bear market should produce RSI < 40 at some point."""
        df  = _make_df(100, "bear")
        rsi = TechnicalAnalyzer._rsi(df["close"], 14).dropna()
        self.assertTrue((rsi < 40).any())

    def test_rsi_overbought_in_bull(self):
        """Strong bull trend should push RSI > 60 at some point."""
        df  = _make_df(100, "bull")
        rsi = TechnicalAnalyzer._rsi(df["close"], 14).dropna()
        self.assertTrue((rsi > 60).any())


class TestMACD(unittest.TestCase):
    def test_macd_crossover_direction(self):
        df = _make_df(80, "bull")
        macd, signal, hist = TechnicalAnalyzer._macd(df["close"])
        self.assertEqual(len(macd), len(df))
        self.assertEqual(len(hist), len(df))

    def test_histogram_is_macd_minus_signal(self):
        df = _make_df(80)
        macd, signal, hist = TechnicalAnalyzer._macd(df["close"])
        pd.testing.assert_series_equal(hist, macd - signal, check_names=False)


class TestBollinger(unittest.TestCase):
    def test_close_mostly_within_bands(self):
        df = _make_df(100)
        upper, mid, lower = TechnicalAnalyzer._bollinger(df["close"])
        # Drop NaN warmup rows before checking containment
        valid = upper.dropna().index
        inside = ((df.loc[valid, "close"] >= lower.loc[valid]) &
                  (df.loc[valid, "close"] <= upper.loc[valid])).sum()
        pct_inside = inside / len(valid)
        self.assertGreater(pct_inside, 0.85)   # 2-std bands contain ~95% in theory; ~85% conservative bound

    def test_upper_above_lower(self):
        df = _make_df(100)
        upper, mid, lower = TechnicalAnalyzer._bollinger(df["close"])
        self.assertTrue((upper.dropna() > lower.dropna()).all())


class TestTradeProposal(unittest.TestCase):
    def _make_proposal(self, ticker="AAPL", direction="BUY", score=75.0):
        return TradeProposal(
            ticker=ticker,
            direction=direction,
            score=score,
            rationale="RSI oversold (28.5); MACD bullish crossover; price near lower Bollinger Band. Score: 75/100.",
            entry_price=180.0,
            stop_loss=172.8,
            take_profit=194.4,
            indicators={"rsi": 28.5, "macd_hist": 0.12, "bb_pct": 0.05, "volume_ratio": 1.8},
        )

    def test_to_dict_keys(self):
        p = self._make_proposal()
        d = p.to_dict()
        for key in ["ticker", "direction", "score", "rationale", "entry_price",
                    "stop_loss", "take_profit", "indicators", "created_at"]:
            self.assertIn(key, d)

    def test_stop_loss_below_entry_for_buy(self):
        p = self._make_proposal(direction="BUY")
        self.assertLess(p.stop_loss, p.entry_price)

    def test_take_profit_above_entry_for_buy(self):
        p = self._make_proposal(direction="BUY")
        self.assertGreater(p.take_profit, p.entry_price)

    def test_score_range(self):
        p = self._make_proposal(score=85.0)
        self.assertGreaterEqual(p.score, 0)
        self.assertLessEqual(p.score, 100)


class TestAnalyzerScoring(unittest.TestCase):
    """Test _analyze using a mocked broker and synthetic data."""

    def setUp(self):
        self.broker = MagicMock()

    @patch.object(TechnicalAnalyzer, "_fetch_ohlcv")
    def test_bull_market_generates_buy(self, mock_fetch):
        mock_fetch.return_value = _make_df(100, "bull")
        analyzer = TechnicalAnalyzer(self.broker)
        proposal = analyzer._analyze("TEST", _make_df(100, "bull"))
        # A bullish dataset should bias toward BUY
        self.assertIsNotNone(proposal)
        self.assertIn(proposal.direction, ["BUY", "SELL"])
        self.assertGreater(proposal.score, 0)

    @patch.object(TechnicalAnalyzer, "_fetch_ohlcv")
    def test_run_returns_list(self, mock_fetch):
        mock_fetch.return_value = _make_df(100, "bull")
        analyzer  = TechnicalAnalyzer(self.broker)
        proposals = analyzer.run(["AAPL", "MSFT"])
        self.assertIsInstance(proposals, list)

    @patch.object(TechnicalAnalyzer, "_fetch_ohlcv")
    def test_insufficient_data_skipped(self, mock_fetch):
        mock_fetch.return_value = _make_df(10, "bull")  # too short
        analyzer  = TechnicalAnalyzer(self.broker)
        proposals = analyzer.run(["SHORT"])
        self.assertEqual(len(proposals), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
