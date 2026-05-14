"""
get_chat_id.py
==============
Run this ONCE after creating your Telegram bot to find your chat ID.

Steps:
  1. Create a bot: open @BotFather in Telegram, send /newbot, follow prompts
  2. Copy your bot token into .env as TELEGRAM_BOT_TOKEN
  3. Send any message to your new bot (e.g. "hello")
  4. Run: python get_chat_id.py
  5. Copy the chat_id shown and add it to .env as TELEGRAM_CHAT_ID
"""

import os
import requests
from dotenv import load_dotenv

load_dotenv()

token = os.getenv("TELEGRAM_BOT_TOKEN", "")
if not token:
    print("ERROR: TELEGRAM_BOT_TOKEN not set in .env")
    exit(1)

url  = f"https://api.telegram.org/bot{token}/getUpdates"
resp = requests.get(url, timeout=10)
data = resp.json()

if not data.get("ok"):
    print(f"Telegram API error: {data}")
    exit(1)

results = data.get("result", [])
if not results:
    print("No messages received yet.")
    print("→ Open your bot in Telegram and send it a message, then re-run this script.")
    exit(0)

print("\nFound messages:")
seen = set()
for update in results:
    msg = update.get("message") or update.get("channel_post")
    if not msg:
        continue
    chat = msg.get("chat", {})
    chat_id   = chat.get("id")
    chat_name = chat.get("first_name") or chat.get("title") or "unknown"
    if chat_id not in seen:
        seen.add(chat_id)
        print(f"  Chat: {chat_name}  →  chat_id = {chat_id}")

print("\nCopy your chat_id into .env as TELEGRAM_CHAT_ID=<your_id>")
