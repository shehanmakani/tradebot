# AGENTS.md

Guidance for AI coding agents working in this repository.

## Setup and tests
```bash
pip install -r requirements.txt pytest
python -m pytest -q      # runs on synthetic data, no API keys needed
```

## Rules
- The Telegram human-approval gate (`approvals/telegram_gate.py`) is mandatory. Never add a code path that places an order without an explicit approval.
- Paper trading is the default. Do not change the default to live trading.
- Every order is a bracket order with stop-loss and take-profit. Do not remove them.
- Never commit secrets; credentials come from `.env` (see `.env.example`).
