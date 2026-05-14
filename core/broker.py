"""
core/broker.py
==============
Alpaca Markets integration. Handles authentication, portfolio queries,
position sizing, and order placement with mandatory stop-loss.
"""

import logging
from dataclasses import dataclass
from typing import Optional

from config import (
    ALPACA_API_KEY, ALPACA_SECRET_KEY, ALPACA_BASE_URL,
    LIVE_TRADING, MAX_POSITION_PCT, STOP_LOSS_PCT,
    DAILY_LOSS_LIMIT_PCT,
)
from core.analyzer import TradeProposal

logger = logging.getLogger(__name__)


@dataclass
class OrderResult:
    success:   bool
    order_id:  Optional[str]
    message:   str


class AlpacaBroker:
    """
    Wrapper around Alpaca's REST API.
    Defaults to PAPER trading — set LIVE_TRADING=true in .env to go live.
    """

    def __init__(self):
        if not ALPACA_API_KEY or not ALPACA_SECRET_KEY:
            raise ValueError("Alpaca API keys not set. Check your .env file.")

        # Import lazily so the module loads even without alpaca-py installed
        from alpaca.trading.client import TradingClient
        from alpaca.data.historical import StockHistoricalDataClient

        self.client = TradingClient(
            api_key=ALPACA_API_KEY,
            secret_key=ALPACA_SECRET_KEY,
            paper=not LIVE_TRADING,
        )
        self.data_client = StockHistoricalDataClient(
            api_key=ALPACA_API_KEY,
            secret_key=ALPACA_SECRET_KEY,
        )

        mode = "LIVE" if LIVE_TRADING else "PAPER"
        logger.info(f"AlpacaBroker initialized — {mode} mode ({ALPACA_BASE_URL})")

    # ── Account info ───────────────────────────────────────────────────────────

    def get_portfolio_value(self) -> float:
        """Return total equity in dollars."""
        account = self.client.get_account()
        return float(account.portfolio_value)

    def get_buying_power(self) -> float:
        account = self.client.get_account()
        return float(account.buying_power)

    def is_market_open(self) -> bool:
        clock = self.client.get_clock()
        return clock.is_open

    def check_daily_loss_limit(self) -> bool:
        """Return True if we've hit the daily loss limit and should halt."""
        account = self.client.get_account()
        equity      = float(account.portfolio_value)
        last_equity = float(account.last_equity)
        if last_equity == 0:
            return False
        daily_pnl_pct = (equity - last_equity) / last_equity
        if daily_pnl_pct <= -DAILY_LOSS_LIMIT_PCT:
            logger.warning(
                f"Daily loss limit hit: {daily_pnl_pct:.2%} loss. Halting all trading."
            )
            return True
        return False

    def get_open_positions(self) -> dict:
        """Return {ticker: qty} for all current positions."""
        positions = self.client.get_all_positions()
        return {p.symbol: float(p.qty) for p in positions}

    def get_eod_summary(self) -> dict:
        """Return end-of-day P&L summary."""
        account  = self.client.get_account()
        equity   = float(account.portfolio_value)
        last_eq  = float(account.last_equity)
        positions = self.client.get_all_positions()
        pos_list = [
            {
                "ticker":       p.symbol,
                "qty":          float(p.qty),
                "market_value": float(p.market_value),
                "unrealized_pl": float(p.unrealized_pl),
                "unrealized_plpc": float(p.unrealized_plpc),
            }
            for p in positions
        ]
        return {
            "equity":        equity,
            "last_equity":   last_eq,
            "daily_pl":      equity - last_eq,
            "daily_pl_pct":  (equity - last_eq) / (last_eq + 1e-9),
            "buying_power":  float(account.buying_power),
            "positions":     pos_list,
        }

    # ── Order execution ────────────────────────────────────────────────────────

    def execute_proposal(self, proposal: TradeProposal) -> OrderResult:
        """
        Place a bracket order (entry + stop-loss + take-profit) for an approved proposal.
        Position size is computed from portfolio value and MAX_POSITION_PCT.
        """
        if self.check_daily_loss_limit():
            return OrderResult(
                success=False,
                order_id=None,
                message="Daily loss limit reached — trade blocked.",
            )

        portfolio_value = self.get_portfolio_value()
        qty = self._compute_qty(portfolio_value, proposal.entry_price)

        if qty < 1:
            return OrderResult(
                success=False,
                order_id=None,
                message=f"Position too small (qty={qty:.2f}) — skipped.",
            )

        try:
            from alpaca.trading.requests import MarketOrderRequest, LimitOrderRequest
            from alpaca.trading.enums import (
                OrderSide, TimeInForce, OrderClass
            )

            side = OrderSide.BUY if proposal.direction == "BUY" else OrderSide.SELL

            # Bracket order: market entry + stop-loss + take-profit
            order_data = MarketOrderRequest(
                symbol=proposal.ticker,
                qty=qty,
                side=side,
                time_in_force=TimeInForce.DAY,
                order_class=OrderClass.BRACKET,
                stop_loss={"stop_price": round(proposal.stop_loss, 2)},
                take_profit={"limit_price": round(proposal.take_profit, 2)},
            )

            order = self.client.submit_order(order_data)
            proposal.order_id = str(order.id)

            logger.info(
                f"Order placed: {proposal.direction} {qty} {proposal.ticker} "
                f"| SL={proposal.stop_loss:.2f} TP={proposal.take_profit:.2f} "
                f"| order_id={order.id}"
            )
            return OrderResult(
                success=True,
                order_id=str(order.id),
                message=f"Order submitted: {proposal.direction} {qty} {proposal.ticker}",
            )

        except Exception as e:
            logger.error(f"Order failed for {proposal.ticker}: {e}", exc_info=True)
            return OrderResult(
                success=False,
                order_id=None,
                message=f"Order error: {str(e)}",
            )

    def cancel_all_pending(self):
        """Cancel any open/pending orders (e.g. if approval window expired)."""
        try:
            self.client.cancel_orders()
            logger.info("All pending orders cancelled.")
        except Exception as e:
            logger.error(f"Error cancelling orders: {e}")

    # ── Helpers ────────────────────────────────────────────────────────────────

    def _compute_qty(self, portfolio_value: float, price: float) -> int:
        """Compute integer share count respecting MAX_POSITION_PCT."""
        max_dollars = portfolio_value * MAX_POSITION_PCT
        qty = int(max_dollars / price)
        return max(0, qty)
