import os

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

# Trending channel ID (must be numeric like -100xxxxxxxxxx)
TRENDING_CHANNEL_ID = int(os.getenv("TRENDING_CHANNEL_ID", "0"))

# Your Telegram user id
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

# TonAPI key
TONAPI_KEY = os.getenv("TONAPI_KEY", "").strip()

# Payment wallet (TON address)
RECEIVE_WALLET = os.getenv("RECEIVE_WALLET", "").strip()

# Refresh trending message every N seconds
REFRESH_SECONDS = int(os.getenv("REFRESH_SECONDS", "20"))

# Leaderboard size (default 10)
LEADERBOARD_TOP_N = int(os.getenv("LEADERBOARD_TOP_N", "10"))

# Optional: force the bot to EDIT an existing channel message as the leaderboard.
# Example: 12288 will edit https://t.me/SpyTonTrending/12288
LEADERBOARD_MESSAGE_ID = int(os.getenv("LEADERBOARD_MESSAGE_ID", "0"))

# Pending invoice expiry (minutes)
PENDING_EXPIRE_MIN = int(os.getenv("PENDING_EXPIRE_MIN", "20"))

# ✅ Organic fill (how many organic tokens to consider)
ORGANIC_FILL_MAX = int(os.getenv("ORGANIC_FILL_MAX", "15"))

# ✅ These usernames MUST NOT contain spaces
TRENDING_CHANNEL_USERNAME = os.getenv("TRENDING_CHANNEL_USERNAME", "@SpyTonTrending")
TRENDING_CHANNEL_USERNAME = TRENDING_CHANNEL_USERNAME.replace(" ", "").strip()

SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "@SpyTonChat")
SUPPORT_USERNAME = SUPPORT_USERNAME.replace(" ", "").strip()

BOOK_BOT_USERNAME = os.getenv("BOOK_BOT_USERNAME", "@SpyTonTrendbot")
BOOK_BOT_USERNAME = BOOK_BOT_USERNAME.replace(" ", "").strip()

# Price table in TON
PRICE_TABLE = {
    # ✅ Updated prices
    "TOP3":  {2: 7, 4: 14, 8: 21, 24: 35},
    "TOP10": {2: 5, 4: 10, 8: 17, 24: 30},
    "ANY":   {2: 3, 4: 6, 8: 11, 24: 18},
}

# Hard checks
if not BOT_TOKEN:
    raise RuntimeError("Missing BOT_TOKEN")
if TRENDING_CHANNEL_ID == 0:
    raise RuntimeError("Missing TRENDING_CHANNEL_ID")
if not RECEIVE_WALLET:
    raise RuntimeError("Missing RECEIVE_WALLET")
