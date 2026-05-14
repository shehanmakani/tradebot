"""
main.py
=======
TradeBot daily pipeline orchestrator.
Runs the full cycle: analyze → enrich → notify → approve → execute → report.

Usage:
  python main.py                 # run full pipeline (scheduled via cron)
  python main.py --paper-test    # run analysis only, no orders
  python main.py --eod-report    # send EOD report only
  python main.py --backtest      # run dry-run analysis on current signals
"""

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

from config import LOG_DIR, LOG_LEVEL, LIVE_TRADING, MAX_DAILY_TRADES
from core.analyzer import TechnicalAnalyzer
from core.broker import AlpacaBroker
from core.llm_context import enrich_proposals
from approvals.telegram_gate import TelegramApprovalGate
from data.trade_log import TradeLog

# ── Logging setup ───────────────────────────────────────────────────────────────
Path(LOG_DIR).mkdir(exist_ok=True)
log_file = Path(LOG_DIR) / f"tradebot_{datetime.now().strftime('%Y%m%d')}.log"

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(log_file),
    ],
)
logger = logging.getLogger(__name__)


def run_pipeline(paper_test: bool = False):
    """Full daily trading pipeline."""
    logger.info("=" * 60)
    mode = "PAPER TEST (no orders)" if paper_test else ("LIVE" if LIVE_TRADING else "PAPER")
    logger.info(f"TradeBot starting — {mode} mode — {datetime.now().strftime('%Y-%m-%d %H:%M ET')}")
    logger.info("=" * 60)

    trade_log = TradeLog()

    # ── Step 1: Initialize broker ──────────────────────────────────────────────
    try:
        broker = AlpacaBroker()
    except Exception as e:
        logger.critical(f"Broker init failed: {e}")
        sys.exit(1)

    # ── Step 2: Safety checks ──────────────────────────────────────────────────
    if not paper_test:
        if not broker.is_market_open():
            logger.info("Market is closed — running analysis only (no orders).")
            paper_test = True

        if broker.check_daily_loss_limit():
            gate = TelegramApprovalGate()
            gate.send_alert("Daily loss limit reached. All trading halted for today.")
            logger.warning("Daily loss limit reached — exiting.")
            return

    # ── Step 3: Technical analysis ─────────────────────────────────────────────
    logger.info("Running technical analysis...")
    analyzer  = TechnicalAnalyzer(broker)
    proposals = analyzer.run()

    if not proposals:
        logger.info("No proposals generated today.")
        gate = TelegramApprovalGate()
        gate.send_alert("📭 No trade proposals today — all tickers below score threshold.")
        return

    # Cap at MAX_DAILY_TRADES (highest-scored first)
    proposals = proposals[:MAX_DAILY_TRADES]
    logger.info(f"Top {len(proposals)} proposals selected (cap={MAX_DAILY_TRADES})")

    # ── Step 4: Optional LLM enrichment ───────────────────────────────────────
    proposals = enrich_proposals(proposals)

    # ── Step 5: Log proposals ──────────────────────────────────────────────────
    trade_log.save_proposals(proposals)

    # ── Step 6: Paper test — just print, no approval gate ─────────────────────
    if paper_test:
        logger.info("Paper test mode — printing proposals:")
        for i, p in enumerate(proposals, 1):
            logger.info(
                f"  #{i} {p.direction} {p.ticker} | score={p.score:.0f} "
                f"| entry={p.entry_price:.2f} | rationale: {p.rationale}"
            )
        logger.info("Paper test complete — no orders placed.")
        return

    # ── Step 7: Send to Telegram & collect approvals ───────────────────────────
    logger.info("Sending proposals to Telegram for approval...")
    gate     = TelegramApprovalGate()
    approved = gate.send_digest_and_collect_approvals(proposals)

    if not approved:
        logger.info("No proposals approved — no trades executed.")
        return

    logger.info(f"{len(approved)} proposal(s) approved — placing orders...")

    # ── Step 8: Execute approved orders ───────────────────────────────────────
    for proposal in approved:
        result = broker.execute_proposal(proposal)
        gate.send_execution_result(proposal, result)
        trade_log.save_execution(proposal, result)

        if not result.success:
            logger.warning(f"Order failed for {proposal.ticker}: {result.message}")

    logger.info("Pipeline complete.")


def run_eod_report():
    """Send EOD portfolio report to Telegram."""
    logger.info("Generating EOD report...")
    broker  = AlpacaBroker()
    gate    = TelegramApprovalGate()
    summary = broker.get_eod_summary()
    gate.send_eod_report(summary)
    logger.info("EOD report sent.")


# ── Entry point ────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="TradeBot — AI-assisted daily trading")
    parser.add_argument("--paper-test",  action="store_true", help="Analyze only, no orders")
    parser.add_argument("--eod-report",  action="store_true", help="Send EOD P&L report")
    parser.add_argument("--backtest",    action="store_true", help="Alias for --paper-test")
    args = parser.parse_args()

    if args.eod_report:
        run_eod_report()
    else:
        run_pipeline(paper_test=args.paper_test or args.backtest)
