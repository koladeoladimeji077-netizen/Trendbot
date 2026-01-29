SpyTON TrendBot (Top 1–10) ✅

Upload all files into Replit.

Secrets:
BOT_TOKEN
TRENDING_CHANNEL_ID
ADMIN_ID
TONAPI_KEY
RECEIVE_WALLET

IMPORTANT:
- BOT_TOKEN must be the real Telegram bot token from @BotFather and MUST contain ':'
  Example: 123456789:AAxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
- If you see "InvalidToken" in logs, regenerate the token in @BotFather.

TRENDING_CHANNEL_USERNAME=@SpyTonTrending
SUPPORT_USERNAME=@SpyTonChat
BOOK_BOT_USERNAME=@SpyTonTrendbot

REFRESH_SECONDS=20
PENDING_EXPIRE_MIN=20
ORGANIC_FILL_MAX=10

Run:
1) Make bot ADMIN in @SpyTonTrending
2) Run Replit
3) DM bot: /posttrending

====================
Deploy on Railway ✅
====================
1) Create a new Railway project → Deploy from GitHub or upload this folder.
2) Set Variables (same as Replit Secrets):
   - BOT_TOKEN
   - TRENDING_CHANNEL_ID
   - ADMIN_ID
   - TONAPI_KEY
   - RECEIVE_WALLET
   Optional:
   - TRENDING_CHANNEL_USERNAME
   - SUPPORT_USERNAME
   - BOOK_BOT_USERNAME
   - REFRESH_SECONDS, PENDING_EXPIRE_MIN, ORGANIC_FILL_MAX

3) Start command:
   python main.py

Railway provides PORT automatically; the bot uses it for /health.
