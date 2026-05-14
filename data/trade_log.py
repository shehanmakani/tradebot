"""
data/trade_log.py
=================
Persists trade proposals and execution results to daily JSON logs.
Provides a simple query interface for reviewing history.
"""

import json
import logging
from datetime import datetime
from pathlib import Path

from config import LOG_DIR
from core.analyzer import TradeProposal

logger = logging.getLogger(__name__)
TRADES_DIR = Path(LOG_DIR) / "trades"


class TradeLog:

    def __init__(self):
        TRADES_DIR.mkdir(parents=True, exist_ok=True)

    def save_proposals(self, proposals: list[TradeProposal]):
        today = datetime.now().strftime("%Y%m%d")
        path  = TRADES_DIR / f"proposals_{today}.json"
        data  = [p.to_dict() for p in proposals]
        path.write_text(json.dumps(data, indent=2, default=str))
        logger.info(f"Proposals saved → {path}")

    def save_execution(self, proposal: TradeProposal, result):
        today  = datetime.now().strftime("%Y%m%d")
        path   = TRADES_DIR / f"executions_{today}.json"
        existing = json.loads(path.read_text()) if path.exists() else []
        existing.append({
            "ticker":    proposal.ticker,
            "direction": proposal.direction,
            "score":     proposal.score,
            "entry":     proposal.entry_price,
            "stop_loss": proposal.stop_loss,
            "take_profit": proposal.take_profit,
            "approved":  proposal.approved,
            "order_id":  result.order_id,
            "success":   result.success,
            "message":   result.message,
            "timestamp": datetime.now().isoformat(),
        })
        path.write_text(json.dumps(existing, indent=2, default=str))
        logger.info(f"Execution logged → {path}")

    def get_recent_proposals(self, days: int = 7) -> list[dict]:
        """Return all proposals from the last N days."""
        results = []
        for path in sorted(TRADES_DIR.glob("proposals_*.json"))[-days:]:
            try:
                results.extend(json.loads(path.read_text()))
            except Exception:
                pass
        return results

    def get_recent_executions(self, days: int = 7) -> list[dict]:
        results = []
        for path in sorted(TRADES_DIR.glob("executions_*.json"))[-days:]:
            try:
                results.extend(json.loads(path.read_text()))
            except Exception:
                pass
        return results

    def print_summary(self, days: int = 30):
        """Print a quick performance summary to stdout."""
        executions = self.get_recent_executions(days)
        if not executions:
            print("No execution history found.")
            return

        total      = len(executions)
        successful = sum(1 for e in executions if e.get("success"))
        buys       = sum(1 for e in executions if e.get("direction") == "BUY")
        sells      = sum(1 for e in executions if e.get("direction") == "SELL")
        top_tickers = {}
        for e in executions:
            t = e.get("ticker", "?")
            top_tickers[t] = top_tickers.get(t, 0) + 1

        print(f"\n{'='*40}")
        print(f"Trade log summary (last {days} days)")
        print(f"{'='*40}")
        print(f"Total orders:    {total}")
        print(f"Successful:      {successful}")
        print(f"BUY / SELL:      {buys} / {sells}")
        print(f"Top tickers:     {sorted(top_tickers.items(), key=lambda x: -x[1])[:5]}")
        print(f"{'='*40}\n")
