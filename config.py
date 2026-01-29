import os


# -------- Helpers --------
def _clean(s: str) -> str:
    return (s or "").strip()


def _validate_bot_token(token: str) -> None:
    """Fail fast with a clear message if BOT_TOKEN is wrong.

    Telegram bot tokens look like:
      123456789:AAxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
    """
    t = _clean(token)
    if not t:
        raise RuntimeError(
            "Missing BOT_TOKEN.\n"
            "Fix: open @BotFather → /mybots → select your bot → API Token → Regenerate, "
            "then set BOT_TOKEN in Railway/Replit Variables."
        )

    if ":" not in t:
        raise RuntimeError(
            "Invalid BOT_TOKEN format (missing ':').\n"
            "A valid token looks like: 123456789:AA....\n"
            "Fix: regenerate your token in @BotFather and paste the full one-line token."
        )

    left, right = t.split(":", 1)
    if not left.isdigit() or len(right) < 20:
        raise RuntimeError(
            "Invalid BOT_TOKEN format.\n"
            "Fix: regenerate the token in @BotFather and paste it exactly (no spaces/new lines)."
        )


BOT_TOKEN = _clean(os.getenv("BOT_TOKEN", ""))
_validate_bot_token(BOT_TOKEN)

# Trending channel ID (must be numeric like -100xxxxxxxxxx)
TRENDING_CHANNEL_ID = int(os.getenv("TRENDING_CHANNEL_ID", "0"))

# Your Telegram user id
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

# TonAPI key
TONAPI_KEY = _clean(os.getenv("TONAPI_KEY", ""))

# Payment wallet (TON address)
RECEIVE_WALLET = _clean(os.getenv("RECEIVE_WALLET", ""))

# Refresh trending message every N seconds
REFRESH_SECONDS = int(os.getenv("REFRESH_SECONDS", "20"))

# Pending invoice expiry (minutes)
PENDING_EXPIRE_MIN = int(os.getenv("PENDING_EXPIRE_MIN", "20"))

# ✅ Organic must be ONLY TOP 1–10
ORGANIC_FILL_MAX = int(os.getenv("ORGANIC_FILL_MAX", "10"))

# ✅ These usernames MUST NOT contain spaces
TRENDING_CHANNEL_USERNAME = _clean(os.getenv("TRENDING_CHANNEL_USERNAME", "@SpyTonTrending")).replace(" ", "")

SUPPORT_USERNAME = _clean(os.getenv("SUPPORT_USERNAME", "@SpyTonChat")).replace(" ", "")

BOOK_BOT_USERNAME = _clean(os.getenv("BOOK_BOT_USERNAME", "@SpyTonTrendbot")).replace(" ", "")

# Price table in TON
PRICE_TABLE = {
    # ✅ Reduced prices
    "TOP3":  {2: 5, 4: 10, 8: 15, 24: 25},
    "TOP10": {2: 3, 4: 6, 8: 10, 24: 18},
    "ANY":   {2: 2, 4: 4, 8: 7, 24: 12},
}

# Hard checks
if TRENDING_CHANNEL_ID == 0:
    raise RuntimeError("Missing TRENDING_CHANNEL_ID")
if not RECEIVE_WALLET:
    raise RuntimeError("Missing RECEIVE_WALLET")
