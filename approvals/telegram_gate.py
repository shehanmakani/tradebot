"""
approvals/telegram_gate.py
===========================
Telegram bot that sends trade proposals to you with ✅/❌ inline buttons.
Approved proposals are queued for execution; rejected ones are logged and dropped.

Setup:
  1. Create a bot via @BotFather → get TELEGRAM_BOT_TOKEN
  2. Message your bot once → run get_chat_id.py to find your TELEGRAM_CHAT_ID
  3. Set both in .env
"""

import json
import logging
import time
from datetime import datetime, timedelta
from typing import Optional

import requests

from config import (
    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, APPROVAL_DEADLINE_MIN
)
from core.analyzer import TradeProposal

logger = logging.getLogger(__name__)

BASE_URL = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"


class TelegramApprovalGate:
    """
    Sends a daily trade digest to Telegram with inline approve/reject buttons.
    Polls for responses until deadline, then returns approved proposals.
    """

    def __init__(self):
        if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
            raise ValueError(
                "Telegram credentials not set. Check TELEGRAM_BOT_TOKEN and "
                "TELEGRAM_CHAT_ID in your .env file."
            )
        self._pending: dict[str, TradeProposal] = {}   # callback_data → proposal
        self._offset = 0

    # ── Public API ─────────────────────────────────────────────────────────────

    def send_digest_and_collect_approvals(
        self, proposals: list[TradeProposal]
    ) -> list[TradeProposal]:
        """
        Main entry point:
          1. Send header message
          2. Send one message per proposal with ✅/❌ buttons
          3. Poll until deadline or all proposals decided
          4. Return approved proposals
        """
        if not proposals:
            self._send_message("📭 No trade proposals today — nothing to approve.")
            return []

        deadline = datetime.now() + timedelta(minutes=APPROVAL_DEADLINE_MIN)
        self._send_header(proposals, deadline)

        # Send individual proposal cards
        for i, p in enumerate(proposals, 1):
            self._send_proposal_card(p, i)
            self._pending[self._proposal_key(p)] = p
            time.sleep(0.5)   # avoid Telegram rate limits

        # Poll for responses
        approved = self._poll_until_deadline(deadline)

        # Send summary
        rejected_count = len(proposals) - len(approved)
        self._send_message(
            f"✅ *Approval window closed*\n"
            f"Approved: {len(approved)} | Rejected/Expired: {rejected_count}\n"
            f"Firing approved orders now..."
        )
        return approved

    def send_execution_result(self, proposal: TradeProposal, order_result):
        """Notify you when an order is submitted."""
        emoji = "✅" if order_result.success else "❌"
        self._send_message(
            f"{emoji} *Order update: {proposal.ticker}*\n"
            f"{order_result.message}\n"
            + (f"Order ID: `{order_result.order_id}`" if order_result.order_id else "")
        )

    def send_eod_report(self, summary: dict):
        """Send end-of-day P&L report."""
        pl_emoji = "📈" if summary["daily_pl"] >= 0 else "📉"
        pl_pct   = summary["daily_pl_pct"] * 100

        lines = [
            f"{pl_emoji} *EOD Portfolio Report — {datetime.now().strftime('%b %d')}*",
            f"Portfolio value: ${summary['equity']:,.2f}",
            f"Daily P&L: ${summary['daily_pl']:+,.2f} ({pl_pct:+.2f}%)",
            f"Buying power: ${summary['buying_power']:,.2f}",
            "",
            "*Open positions:*",
        ]

        for pos in summary.get("positions", []):
            pct = pos["unrealized_plpc"] * 100
            e = "📈" if pos["unrealized_pl"] >= 0 else "📉"
            lines.append(
                f"  {e} {pos['ticker']}: {pos['qty']:.0f} shares | "
                f"P&L ${pos['unrealized_pl']:+,.2f} ({pct:+.2f}%)"
            )

        if not summary.get("positions"):
            lines.append("  (no open positions)")

        self._send_message("\n".join(lines))

    def send_alert(self, message: str):
        """Send an urgent alert message."""
        self._send_message(f"🚨 *ALERT*\n{message}")

    # ── Internal messaging ─────────────────────────────────────────────────────

    def _send_header(self, proposals: list[TradeProposal], deadline: datetime):
        dl_str = deadline.strftime("%I:%M %p ET")
        msg = (
            f"📊 *TradeBot Daily Digest — {datetime.now().strftime('%b %d, %Y')}*\n"
            f"{len(proposals)} proposal(s) require your approval.\n"
            f"⏰ Deadline: *{dl_str}* — unapproved trades will be skipped.\n\n"
            f"Review each proposal below 👇"
        )
        self._send_message(msg)

    def _send_proposal_card(self, proposal: TradeProposal, index: int):
        """Send a formatted proposal card with approve/reject buttons."""
        ind      = proposal.indicators
        dir_emoji = "🟢" if proposal.direction == "BUY" else "🔴"
        key      = self._proposal_key(proposal)

        lines = [
            f"{dir_emoji} *#{index}: {proposal.direction} {proposal.ticker}*",
            f"Score: `{proposal.score:.0f}/100` | Entry: `${proposal.entry_price:.2f}`",
            f"Stop-loss: `${proposal.stop_loss:.2f}` | Take-profit: `${proposal.take_profit:.2f}`",
            "",
            f"📐 *Indicators*",
            f"  RSI: `{ind.get('rsi', 0):.1f}`  "
            f"MACD hist: `{ind.get('macd_hist', 0):.4f}`  "
            f"BB%: `{ind.get('bb_pct', 0):.2f}`",
            f"  Vol ratio: `{ind.get('volume_ratio', 0):.2f}×`  "
            f"MA cross: `{'↑' if ind.get('ma_cross', 0) > 0 else '↓'}`",
            "",
            f"📝 *Rationale*",
            f"{proposal.rationale}",
        ]

        if proposal.llm_context:
            lines += ["", f"🤖 *AI Context*", f"_{proposal.llm_context}_"]

        text = "\n".join(lines)

        keyboard = {
            "inline_keyboard": [[
                {"text": "✅ Approve", "callback_data": f"approve:{key}"},
                {"text": "❌ Reject",  "callback_data": f"reject:{key}"},
            ]]
        }

        self._send_message(text, reply_markup=keyboard)

    # ── Polling ────────────────────────────────────────────────────────────────

    def _poll_until_deadline(self, deadline: datetime) -> list[TradeProposal]:
        """Poll Telegram updates until all proposals decided or deadline passed."""
        approved = []
        decided  = set()

        logger.info(f"Polling for approvals until {deadline.strftime('%H:%M')}")

        while datetime.now() < deadline:
            if len(decided) == len(self._pending):
                break

            updates = self._get_updates()
            for update in updates:
                cb = update.get("callback_query")
                if not cb:
                    continue

                data      = cb.get("data", "")
                cb_id     = cb["id"]
                parts     = data.split(":", 1)
                action, key = parts[0], parts[1] if len(parts) == 2 else ""

                if key in decided or key not in self._pending:
                    self._answer_callback(cb_id, "Already processed.")
                    continue

                proposal = self._pending[key]
                decided.add(key)

                if action == "approve":
                    proposal.approved = True
                    approved.append(proposal)
                    self._answer_callback(cb_id, f"✅ {proposal.ticker} approved!")
                    logger.info(f"Approved: {proposal.ticker}")
                else:
                    proposal.approved = False
                    self._answer_callback(cb_id, f"❌ {proposal.ticker} rejected.")
                    logger.info(f"Rejected: {proposal.ticker}")

            time.sleep(5)   # poll every 5 seconds

        # Mark any unresponded proposals as expired
        for key, proposal in self._pending.items():
            if key not in decided:
                proposal.approved = False
                logger.info(f"Expired (no response): {proposal.ticker}")

        return approved

    # ── Telegram API helpers ───────────────────────────────────────────────────

    def _send_message(self, text: str, reply_markup: dict = None) -> Optional[dict]:
        payload = {
            "chat_id":    TELEGRAM_CHAT_ID,
            "text":       text,
            "parse_mode": "Markdown",
        }
        if reply_markup:
            payload["reply_markup"] = json.dumps(reply_markup)

        try:
            resp = requests.post(f"{BASE_URL}/sendMessage", json=payload, timeout=10)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.error(f"Telegram sendMessage failed: {e}")
            return None

    def _get_updates(self) -> list:
        try:
            resp = requests.get(
                f"{BASE_URL}/getUpdates",
                params={"offset": self._offset, "timeout": 3},
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
            updates = data.get("result", [])
            if updates:
                self._offset = updates[-1]["update_id"] + 1
            return updates
        except Exception as e:
            logger.error(f"Telegram getUpdates failed: {e}")
            return []

    def _answer_callback(self, callback_query_id: str, text: str):
        try:
            requests.post(
                f"{BASE_URL}/answerCallbackQuery",
                json={"callback_query_id": callback_query_id, "text": text},
                timeout=5,
            )
        except Exception:
            pass

    @staticmethod
    def _proposal_key(proposal: TradeProposal) -> str:
        return f"{proposal.ticker}_{proposal.direction}"
