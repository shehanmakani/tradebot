"""
TradeBot Configuration
=====================
Edit these settings before running. Use .env file for secrets (never hardcode keys).
"""

import os
from dotenv import load_dotenv

load_dotenv()

# ─── Broker ────────────────────────────────────────────────────────────────────
ALPACA_API_KEY    = os.getenv("ALPACA_API_KEY", "")
ALPACA_SECRET_KEY = os.getenv("ALPACA_SECRET_KEY", "")
ALPACA_BASE_URL   = os.getenv("ALPACA_BASE_URL", "https://paper-api.alpaca.markets")  # paper trading by default
LIVE_TRADING      = os.getenv("LIVE_TRADING", "false").lower() == "true"  # flip to true ONLY after paper validation

# ─── Telegram Approval Gate ────────────────────────────────────────────────────
TELEGRAM_BOT_TOKEN  = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID    = os.getenv("TELEGRAM_CHAT_ID", "")  # your personal chat ID

# ─── Optional: LLM context enrichment ─────────────────────────────────────────
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")   # for narrative trade rationale
USE_LLM_CONTEXT   = os.getenv("USE_LLM_CONTEXT", "false").lower() == "true"

# ─── Watchlist ────────────────────────────────────────────────────────────────
WATCHLIST = [
    "AAPL", "MSFT", "NVDA", "GOOGL", "AMZN",
    "META", "TSLA", "JPM", "V", "UNH",
    "SPY", "QQQ",   # index ETFs for macro context
]

# ─── Risk Controls (CRITICAL — do not loosen without paper trading first) ──────
MAX_POSITION_PCT      = 0.05     # max 5% of portfolio per position
MAX_DAILY_TRADES      = 5        # hard cap on new trades per day
STOP_LOSS_PCT         = 0.04     # 4% stop-loss on every order
TAKE_PROFIT_PCT       = 0.08     # 8% take-profit
DAILY_LOSS_LIMIT_PCT  = 0.02     # halt all trading if portfolio down 2% in a day
MIN_SCORE_TO_TRADE    = 60       # minimum composite signal score (0–100)
APPROVAL_DEADLINE_MIN = 30       # minutes after digest sent before proposal expires

# ─── Technical Indicator Thresholds ───────────────────────────────────────────
RSI_OVERSOLD    = 30
RSI_OVERBOUGHT  = 70
MACD_SIGNAL_LAG = 9
BB_WINDOW       = 20
BB_STD          = 2.0
MA_SHORT        = 20
MA_LONG         = 50
VOLUME_SPIKE_X  = 1.5   # flag if volume > 1.5× 20-day average

# ─── Schedule ─────────────────────────────────────────────────────────────────
ANALYSIS_TIME   = "08:30"   # ET — pre-market analysis run
APPROVAL_TIME   = "09:00"   # ET — digest sent to Telegram
MARKET_OPEN     = "09:30"   # ET — orders fire after approval
MARKET_CLOSE    = "16:00"   # ET — EOD P&L report

# ─── Logging ──────────────────────────────────────────────────────────────────
LOG_DIR  = "logs"
LOG_LEVEL = "INFO"
