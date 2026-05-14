"""
core/llm_context.py
===================
Optional module: enriches trade proposals with LLM-generated market narrative.
Uses Anthropic Claude to add macro context, sector analysis, and plain-English rationale.
Set USE_LLM_CONTEXT=true and ANTHROPIC_API_KEY in .env to enable.
"""

import logging
from typing import Optional

from config import ANTHROPIC_API_KEY, USE_LLM_CONTEXT
from core.analyzer import TradeProposal

logger = logging.getLogger(__name__)


def enrich_proposals(proposals: list[TradeProposal]) -> list[TradeProposal]:
    """Add LLM-generated context to each proposal. No-op if disabled."""
    if not USE_LLM_CONTEXT:
        return proposals
    if not ANTHROPIC_API_KEY:
        logger.warning("USE_LLM_CONTEXT=true but ANTHROPIC_API_KEY not set. Skipping.")
        return proposals

    enricher = LLMContextEnricher()
    for proposal in proposals:
        try:
            proposal.llm_context = enricher.generate_context(proposal)
        except Exception as e:
            logger.error(f"LLM enrichment failed for {proposal.ticker}: {e}")
            proposal.llm_context = "LLM context unavailable."

    return proposals


class LLMContextEnricher:
    """Calls Claude to generate plain-English trade rationale."""

    def __init__(self):
        import anthropic
        self.client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

    def generate_context(self, proposal: TradeProposal) -> str:
        ind = proposal.indicators
        prompt = f"""You are a concise, analytical trading assistant.
        
Ticker: {proposal.ticker}
Proposed direction: {proposal.direction}
Technical rationale: {proposal.rationale}

Key indicators:
- RSI: {ind.get('rsi', 'N/A'):.1f}
- MACD histogram: {ind.get('macd_hist', 'N/A'):.4f}
- Bollinger %B: {ind.get('bb_pct', 'N/A'):.2f}
- MA{20} vs MA{50}: {'MA20 > MA50 (uptrend)' if ind.get('ma_cross', 0) > 0 else 'MA20 < MA50 (downtrend)'}
- Volume ratio: {ind.get('volume_ratio', 'N/A'):.2f}x average

In 2–3 sentences, provide additional market context or risk considerations for this trade.
Be direct and factual. Do not recommend whether to approve or reject."""

        message = self.client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=200,
            messages=[{"role": "user", "content": prompt}],
        )
        return message.content[0].text.strip()
