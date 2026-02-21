
# ------------------- error handler -------------------
async def error_handler(update, context):
    try:
        print("❌ ERROR:", context.error)
    except Exception:
        pass

    try:
        if isinstance(update, Update) and update.effective_message:
            await update.effective_message.reply_text(
                "❌ Bot error happened. Please try again in 10 seconds.\n"
                "If it keeps happening, send me a screenshot of the console error."
            )
    except Exception:
        pass

import uuid
import threading
import asyncio
import hashlib
import datetime

from flask import Flask
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest, RetryAfter, TelegramError
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ConversationHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

from config import (
    BOT_TOKEN,
    TRENDING_CHANNEL_ID,
    ADMIN_ID,
    TONAPI_KEY,
    RECEIVE_WALLET,
    REFRESH_SECONDS,
    PRICE_TABLE,
    PENDING_EXPIRE_MIN,
    ORGANIC_FILL_MAX,
    TRENDING_CHANNEL_USERNAME,
    SUPPORT_USERNAME,
    BOOK_BOT_USERNAME,
    LEADERBOARD_TOP_N,
    LEADERBOARD_MESSAGE_ID,
)

from db import (
    init_db,
    now_ts,
    create_booking,
    get_booking,
    update_booking_status,
    list_active_bookings,
    expire_active_bookings,
    expire_pending_bookings,
    get_meta,
    set_meta,
    list_pending_by_user,
    count_locked,
    earliest_unlock,
    fmt_wait,
    update_links_for_token,
    get_locked_by_slot,
    update_booking_times,
    expire_booking,
)

from tonapi import find_payment_tx
from ranking import build_trending_message
from tokeninfo import token_card
from organic_scanner import get_organic_top

# ------------------- concurrency guards -------------------
# Prevent multiple refresh jobs (or callbacks) from running at the same time.
REFRESH_LOCK = asyncio.Lock()
# Prevent duplicate "Initializing..." leaderboard posts when two tasks race.
TRENDING_MSG_LOCK = asyncio.Lock()

async def safe_edit_message(q, text: str, **kwargs):
    """Edit callback message; if Telegram refuses (old message, etc.), fallback to sending."""
    try:
        await q.edit_message_text(text, **kwargs)
        return
    except BadRequest as e:
        # Typical cases: "Message can't be edited", "message to edit not found"
        print("safe_edit_message BadRequest:", e)
    except Exception as e:
        print("safe_edit_message error:", e)

    # Fallback: send a new message to the same chat so user doesn't see "Bot error".
    try:
        await q.message.reply_text(text, **kwargs)
    except Exception as e:
        print("safe_edit_message fallback send failed:", e)

# Booking flow states
S_TOKEN, S_TG, S_CHART, S_SLOT, S_HOURS, S_INVOICE = range(6)

app = Flask(__name__)

@app.get("/")
def home():
    return "SpyTON TrendBot running ✅"

@app.get("/ping")
def ping():
    return "pong ✅"

@app.get("/health")
def health():
    return "ok ✅"

def run_web():
    app.run(host="0.0.0.0", port=8080)

def is_admin(uid: int) -> bool:
    return uid == ADMIN_ID

def kb_main():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔥 Book Trending", callback_data="book")],
        [InlineKeyboardButton("📌 My Pending Payments", callback_data="mypending")],
        [InlineKeyboardButton("💬 Support", url=f"https://t.me/{SUPPORT_USERNAME.replace('@','')}")],
    ])


def kb_channel():
    # Inline keyboard for CHANNEL posts (channels support URL buttons only)
    bot_user = BOOK_BOT_USERNAME.replace("@", "").strip()
    sup_user = SUPPORT_USERNAME.replace("@", "").strip()
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔥 Book Trending", url=f"https://t.me/{bot_user}")],
        [InlineKeyboardButton("💬 Support", url=f"https://t.me/{sup_user}")],
    ])

def kb_slot():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🏆 Top-3 Slot", callback_data="slot|TOP3")],
        [InlineKeyboardButton("✅ Top-10 Slot", callback_data="slot|TOP10")],
        [InlineKeyboardButton("🎯 Any Available", callback_data="slot|ANY")],
        [InlineKeyboardButton("⬅️ Back", callback_data="back_home")],
    ])

def kb_hours(slot_type: str):
    hours = sorted(list(PRICE_TABLE.get(slot_type, {}).keys()))
    rows = []
    for h in hours:
        price = PRICE_TABLE[slot_type][h]
        rows.append([InlineKeyboardButton(f"{h}h — {price} TON", callback_data=f"hrs|{h}")])
    rows.append([InlineKeyboardButton("⬅️ Back", callback_data="back_slot")])
    return InlineKeyboardMarkup(rows)

def kb_invoice(booking_id: str):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Verify Payment", callback_data=f"verify|{booking_id}")],
        [InlineKeyboardButton("⬅️ Back Home", callback_data="back_home")]
    ])

def escape_html(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def fmt_time_left(end_at: int) -> str:
    """Return a compact remaining time string like '24 Hours' / '2h 15m'."""
    try:
        end_at = int(end_at)
    except Exception:
        return ""
    s = max(0, end_at - now_ts())
    h = s // 3600
    m = (s % 3600) // 60
    if h <= 0 and m <= 0:
        return "0m"
    if h > 0 and m == 0:
        # Match the docs screenshot style
        return f"{h} Hours" if h != 1 else "1 Hour"
    if h <= 0:
        return f"{m}m"
    return f"{h}h {m}m"


async def announce_trending_started(app_: Application, booking: dict, trending_url: str):
    """Post a 'New token is trending' notification into the trending channel.

    Guarded so we don't spam if user taps Verify multiple times.
    """
    try:
        booking_id = (booking or {}).get("id") or ""
        if booking_id:
            if (get_meta(f"announced_{booking_id}") or "") == "1":
                return

        token = (booking or {}).get("token_input") or ""
        info = token_card(token, TONAPI_KEY)
        sym = escape_html((info or {}).get("symbol") or "???")

        chart_url = ((booking or {}).get("chart_link") or "").strip() or ((info or {}).get("pairUrl") or "").strip()
        tg_url = ((booking or {}).get("telegram_link") or "").strip()

        ends_in = fmt_time_left(int((booking or {}).get("end_at") or 0))
        if not ends_in:
            try:
                ends_in = f"{int((booking or {}).get('hours') or 0)} Hours"
            except Exception:
                ends_in = ""

        # Links row (keeps the message compact like the example)
        links = []
        if chart_url:
            links.append(f"<a href='{escape_html(chart_url)}'>Chart</a>")
        if token:
            links.append(f"<a href='https://tonviewer.com/jetton/{escape_html(token)}'>Explorer</a>")
        if trending_url:
            links.append(f"<a href='{escape_html(trending_url)}'>Trending</a>")
        if tg_url:
            links.append(f"<a href='{escape_html(tg_url)}'>Telegram</a>")
        links_txt = " | ".join(links)

        text = (
            "<b>TON TRENDING</b>\n"
            f"✅ <b>New Token is Trending - {sym}</b>\n\n"
            f"CA: <code>{escape_html(token)}</code>\n"
            f"Ends in: {escape_html(ends_in)}\n"
            f"{links_txt}"
        )

        await app_.bot.send_message(
            chat_id=TRENDING_CHANNEL_ID,
            text=text,
            parse_mode="HTML",
            disable_web_page_preview=False,
        )

        if booking_id:
            set_meta(f"announced_{booking_id}", "1")

    except Exception as e:
        print("announce_trending_started error:", e)

SLOT_LIMIT = {"TOP3": 3, "TOP10": 10, "ANY": 10}

def slot_is_full(slot_type: str) -> bool:
    return count_locked(slot_type) >= SLOT_LIMIT[slot_type]

def next_free_text(slot_type: str) -> str:
    t = earliest_unlock(slot_type)
    if not t:
        return "Soon"
    return fmt_wait(t)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text(
        "📈 <b>SpyTON Trending Bot</b>\n\n"
        "Book a slot → Pay → Verify ✅\n"
        f"Trending channel: <b>{TRENDING_CHANNEL_USERNAME}</b>",
        reply_markup=kb_main(),
        parse_mode="HTML"
    )

async def admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    await update.message.reply_text(
        "🛠 <b>Admin Panel</b>\n\n"
        "/posttrending — create trending message\n"
        "/refresh — force refresh now\n"
        "\n"
        "Manual override (no-memo payments):\n"
        "/admin_addslot <slot#> <token> [symbol] <hours> <tg|skip> <chart|skip>\n"
        "/admin_addslot_at <slot#> <token> [symbol] <hours> <start_utc_iso> <tg|skip> <chart|skip>\n"
        "/admin_extendslot <slot#> <hours>\n"
        "/admin_forceslot <slot#> <token> [symbol] <hours> <tg|skip> <chart|skip>",
        parse_mode="HTML"
    )

def _parse_start_iso(s: str) -> int:
    """Parse ISO string like 2026-01-30T01:13:00Z into unix ts (UTC)."""
    s = (s or "").strip()
    if not s:
        return 0
    # Accept trailing Z
    if s.endswith("Z"):
        s2 = s[:-1]
        dt = datetime.datetime.fromisoformat(s2)
        return int(dt.replace(tzinfo=datetime.timezone.utc).timestamp())
    # If timezone provided, respect; else treat as UTC
    dt = datetime.datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return int(dt.timestamp())

def _infer_slot_type(slot_no: int) -> str:
    return "TOP3" if int(slot_no) <= 3 else "TOP10"

def _parse_admin_add_args(args: list[str]):
    """Supports:
    /admin_addslot <slot> <token> <hours> <tg> <chart>
    /admin_addslot <slot> <token> <symbol> <hours> <tg> <chart>
    Returns (slot_no, token, hours, tg_raw, chart_raw).
    """
    if len(args) < 5:
        return None
    slot_no = int(args[0])
    token = args[1]

    # If args[2] is hours, then no symbol. Otherwise symbol is present.
    if args[2].isdigit():
        hours = int(args[2])
        tg_raw = args[3]
        chart_raw = args[4] if len(args) >= 5 else "skip"
        return slot_no, token, hours, tg_raw, chart_raw

    # Has symbol
    if len(args) < 6 or not args[3].isdigit():
        return None
    hours = int(args[3])
    tg_raw = args[4]
    chart_raw = args[5] if len(args) >= 6 else "skip"
    return slot_no, token, hours, tg_raw, chart_raw

async def _admin_addslot_common(update: Update, context: ContextTypes.DEFAULT_TYPE, *, force: bool = False, start_at: int = 0):
    if not is_admin(update.effective_user.id):
        return
    if not context.args:
        await update.message.reply_text(
            "Usage:\n"
            "/admin_addslot <slot#> <token> [symbol] <hours> <tg|skip> <chart|skip>"
        )
        return

    try:
        parsed = _parse_admin_add_args(context.args)
    except Exception:
        parsed = None
    if not parsed:
        await update.message.reply_text(
            "❌ Invalid format.\n"
            "Try:\n"
            "/admin_addslot 3 EQ... OTON 12 https://t.me/... https://dexscreener.com/...\n"
            "or:\n"
            "/admin_addslot 3 EQ... 12 https://t.me/... skip"
        )
        return

    slot_no, token, hours, tg_raw, chart_raw = parsed
    if slot_no < 1 or slot_no > int(LEADERBOARD_TOP_N or 10):
        await update.message.reply_text(f"❌ Slot must be between 1 and {int(LEADERBOARD_TOP_N or 10)}")
        return
    if hours <= 0:
        await update.message.reply_text("❌ Hours must be > 0")
        return

    tg = _normalize_tg_link(tg_raw)
    chart = _normalize_url(chart_raw)
    if tg_raw.lower() != "skip" and not tg:
        await update.message.reply_text("❌ Invalid TG link. Use https://t.me/... or 'skip'.")
        return
    if chart_raw.lower() != "skip" and not chart:
        await update.message.reply_text("❌ Invalid chart link. Use https://... or 'skip'.")
        return

    locked = get_locked_by_slot(slot_no)
    if locked and not force:
        await update.message.reply_text(
            f"⚠️ Slot #{slot_no} is already occupied by {locked.get('token_input','?')} (status {locked.get('status')}).\n"
            f"Use /admin_forceslot {slot_no} ... to replace it."
        )
        return
    if locked and force:
        try:
            expire_booking(locked["id"])
        except Exception as e:
            print("expire_booking failed:", e)

    if start_at <= 0:
        start_at = now_ts()
    end_at = start_at + (hours * 3600)

    slot_type = _infer_slot_type(slot_no)

    # If chart skipped, try auto from token_card
    if not chart:
        try:
            info = await asyncio.to_thread(token_card, token, TONAPI_KEY)
            chart = (info.get("pairUrl") or "").strip()
        except Exception:
            chart = ""

    booking_id = str(uuid.uuid4())
    create_booking({
        "id": booking_id,
        "user_id": ADMIN_ID,
        "username": "admin",
        "token_input": token,
        "telegram_link": tg or "",
        "chart_link": chart or "",
        "slot_type": slot_type,
        "slot_no": int(slot_no),
        "hours": int(hours),
        "price_ton": 0.0,
        "memo": "MANUAL",
        "status": "ACTIVE",
        "created_at": now_ts(),
        "start_at": int(start_at),
        "end_at": int(end_at),
        "paid_tx_hash": "MANUAL",
    })

    try:
        async with REFRESH_LOCK:
            await refresh_trending(context.application)
    except Exception as e:
        print("refresh after admin_addslot failed:", e)

    await update.message.reply_text(
        f"✅ Added token to slot #{slot_no} for {hours}h (manual).\nBooking id: {booking_id}"
    )

async def admin_addslot(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _admin_addslot_common(update, context, force=False, start_at=0)

async def admin_forceslot(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _admin_addslot_common(update, context, force=True, start_at=0)

async def admin_addslot_at(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    # Format: /admin_addslot_at <slot> <token> [symbol] <hours> <start_utc_iso> <tg> <chart>
    if not context.args or len(context.args) < 6:
        await update.message.reply_text(
            "Usage:\n/admin_addslot_at <slot#> <token> [symbol] <hours> <start_utc_iso> <tg|skip> <chart|skip>\n"
            "Example:\n/admin_addslot_at 3 EQ... OTON 12 2026-01-30T01:13:00Z https://t.me/... https://dexscreener.com/..."
        )
        return

    # Try parse with/without symbol.
    try:
        slot_no = int(context.args[0])
        token = context.args[1]
        # detect if symbol present
        if context.args[2].isdigit():
            hours = int(context.args[2])
            start_iso = context.args[3]
            tg_raw = context.args[4]
            chart_raw = context.args[5] if len(context.args) >= 6 else "skip"
        else:
            if len(context.args) < 7 or not context.args[3].isdigit():
                raise ValueError("bad args")
            hours = int(context.args[3])
            start_iso = context.args[4]
            tg_raw = context.args[5]
            chart_raw = context.args[6] if len(context.args) >= 7 else "skip"
    except Exception:
        await update.message.reply_text("❌ Invalid format. See /admin for examples.")
        return

    start_at = 0
    try:
        start_at = _parse_start_iso(start_iso)
    except Exception:
        start_at = 0
    if start_at <= 0:
        await update.message.reply_text("❌ Invalid start time. Use ISO like 2026-01-30T01:13:00Z")
        return

    # Reuse common logic by rebuilding args without start
    context.args = [str(slot_no), token, str(hours), tg_raw, chart_raw]
    await _admin_addslot_common(update, context, force=False, start_at=start_at)

async def admin_extendslot(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    if not context.args or len(context.args) < 2:
        await update.message.reply_text("Usage: /admin_extendslot <slot#> <hours>")
        return
    try:
        slot_no = int(context.args[0])
        add_h = int(context.args[1])
    except Exception:
        await update.message.reply_text("❌ Invalid numbers.")
        return
    if add_h <= 0:
        await update.message.reply_text("❌ Hours must be > 0")
        return
    b = get_locked_by_slot(slot_no)
    if not b or b.get("status") != "ACTIVE":
        await update.message.reply_text(f"❌ No ACTIVE booking found in slot #{slot_no}.")
        return
    new_end = int(b.get("end_at") or now_ts()) + (add_h * 3600)
    try:
        update_booking_times(b["id"], int(b.get("start_at") or now_ts()), new_end)
    except Exception as e:
        print("update_booking_times failed:", e)
        await update.message.reply_text("❌ Failed to extend (db). Try again.")
        return
    try:
        async with REFRESH_LOCK:
            await refresh_trending(context.application)
    except Exception as e:
        print("refresh after extend failed:", e)
    await update.message.reply_text(f"✅ Extended slot #{slot_no} by {add_h}h.")

async def on_main_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data

    if data == "book":
        await q.edit_message_text(
            "📌 <b>Send your TOKEN address</b>\n\n"
            "Example:\n<code>EQ....</code>\n\n"
            "✅ Bot will auto-fetch name/price/volume + links.",
            parse_mode="HTML"
        )
        return S_TOKEN

    if data == "mypending":
        user_id = q.from_user.id
        pend = list_pending_by_user(user_id)
        if not pend:
            await q.edit_message_text("✅ You have no pending payments.", reply_markup=kb_main())
            return ConversationHandler.END

        txt = ["🧾 <b>Your pending invoices</b>\n"]
        for b in pend:
            txt.append(
                f"• <code>{b['id']}</code> | {b['slot_type']} | {b['hours']}h | "
                f"<b>{b['price_ton']} TON</b> | memo: <code>{b['memo']}</code>"
            )
        await q.edit_message_text("\n".join(txt), parse_mode="HTML", reply_markup=kb_main())
        return ConversationHandler.END

    if data == "back_home":
        await q.edit_message_text(
            "📈 <b>SpyTON Trending Bot</b>\n\nChoose an option:",
            reply_markup=kb_main(),
            parse_mode="HTML"
        )
        return ConversationHandler.END

    return ConversationHandler.END

async def token_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    token_input = (update.message.text or "").strip().replace(" ", "")
    if len(token_input) < 20:
        await update.message.reply_text("❌ Invalid token address. Try again.")
        return S_TOKEN

    try:
        info = await asyncio.to_thread(token_card, token_input, TONAPI_KEY)
    except Exception as e:
        print('token_card error:', e)
        await update.message.reply_text('❌ Could not fetch token info right now. Try again.')
        return S_TOKEN

    preview = (
        f"✅ Token detected:\n"
        f"<b>{escape_html(info['name'])}</b> ({escape_html(info['symbol'])})\n"
        f"💰 Price: <b>${info['price']:,.6f}</b>\n"
        f"📊 24h Vol: <b>${info['volume24h']:,.0f}</b>\n"
        f"💦 Liquidity: <b>${info['liquidity']:,.0f}</b>\n"
        + (f"📈 Chart: {escape_html(info.get('pairUrl','') or 'auto')}")
        + "\n\n"
        "Now send your <b>Telegram link</b> (project group/channel)\n"
        "Example: <code>https://t.me/MyTokenPortal</code>\n"
        "Type <code>skip</code> if you don’t want to show TG link."
    )

    context.user_data["token_input"] = token_input
    context.user_data["token_info"] = info
    await update.message.reply_text(preview, parse_mode="HTML", disable_web_page_preview=True)
    return S_TG


def _normalize_tg_link(text: str) -> str:
    t = (text or "").strip()
    if not t:
        return ""
    if t.lower() == "skip":
        return ""
    if t.startswith("@"):  # @username
        return "https://t.me/" + t[1:]
    if t.startswith("t.me/"):
        return "https://" + t
    if t.startswith("https://t.me/"):
        return t
    if t.startswith("http://t.me/"):
        return "https://" + t[len("http://") :]
    return ""


def _normalize_url(text: str) -> str:
    t = (text or "").strip()
    if not t or t.lower() == "skip":
        return ""
    if t.startswith("http://") or t.startswith("https://"):
        return t
    return ""


async def tg_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = (update.message.text or "").strip()
    tg = _normalize_tg_link(raw)
    if raw.lower() != "skip" and not tg:
        await update.message.reply_text(
            "❌ Invalid Telegram link. Send like <code>https://t.me/YourPortal</code> or type <code>skip</code>.",
            parse_mode="HTML",
        )
        return S_TG

    context.user_data["telegram_link"] = tg

    info = context.user_data.get("token_info") or {}
    auto_chart = (info.get("pairUrl") or "").strip()
    msg = (
        "✅ Telegram saved.\n\n"
        "Now send your <b>Chart link</b> (Dexscreener / STON / DeDust).\n"
        "Type <code>skip</code> to use auto chart.\n\n"
        f"Auto chart detected: {escape_html(auto_chart) if auto_chart else 'none'}"
    )
    await update.message.reply_text(msg, parse_mode="HTML", disable_web_page_preview=True)
    return S_CHART


async def chart_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    raw = (update.message.text or "").strip()
    url = _normalize_url(raw)
    if raw.lower() != "skip" and not url:
        await update.message.reply_text(
            "❌ Invalid chart link. Send a full link starting with https:// (or type <code>skip</code>).",
            parse_mode="HTML",
        )
        return S_CHART

    info = context.user_data.get("token_info") or {}
    auto_chart = (info.get("pairUrl") or "").strip()
    chart = url or auto_chart
    context.user_data["chart_link"] = chart

    await update.message.reply_text(
        "✅ Links saved. Now choose slot type:",
        parse_mode="HTML",
        reply_markup=kb_slot(),
        disable_web_page_preview=True,
    )
    return S_SLOT

async def slot_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data

    if data == "back_home":
        await q.edit_message_text("Back home ✅", reply_markup=kb_main())
        return ConversationHandler.END

    if data.startswith("slot|"):
        slot_type = data.split("|", 1)[1]

        if slot_is_full(slot_type):
            wait = next_free_text(slot_type)
            await q.edit_message_text(
                f"❌ <b>{slot_type}</b> is currently FULL.\n\n"
                f"⏳ Next free slot in: <b>{wait}</b>\n\n"
                f"Try again later or pick another slot type.",
                parse_mode="HTML",
                reply_markup=kb_slot()
            )
            return S_SLOT

        context.user_data["slot_type"] = slot_type
        await q.edit_message_text(
            f"✅ Slot: <b>{slot_type}</b>\n\nChoose duration:",
            parse_mode="HTML",
            reply_markup=kb_hours(slot_type)
        )
        return S_HOURS

    return S_SLOT

async def hours_chosen(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data

    if data == "back_slot":
        await q.edit_message_text("Choose slot type:", reply_markup=kb_slot())
        return S_SLOT

    if not data.startswith("hrs|"):
        return S_HOURS

    hours = int(data.split("|", 1)[1])
    slot_type = context.user_data["slot_type"]
    token_input = context.user_data["token_input"]

    if slot_is_full(slot_type):
        wait = next_free_text(slot_type)
        await q.edit_message_text(
            f"❌ <b>{slot_type}</b> just became FULL.\n\n"
            f"⏳ Next free slot in: <b>{wait}</b>\n\n"
            f"Try again later.",
            parse_mode="HTML",
            reply_markup=kb_slot()
        )
        return S_SLOT

    if hours not in PRICE_TABLE.get(slot_type, {}):
        await q.edit_message_text("❌ Invalid duration. Try again.")
        return S_HOURS

    price_ton = float(PRICE_TABLE[slot_type][hours])
    booking_id = uuid.uuid4().hex[:10].upper()
    memo = f"SPYTON-{booking_id}"

    create_booking({
        "id": booking_id,
        "user_id": q.from_user.id,
        "username": q.from_user.username or "",
        "token_input": token_input,
        "telegram_link": context.user_data.get("telegram_link", "") or "",
        "chart_link": context.user_data.get("chart_link", "") or "",
        "slot_type": slot_type,
        "hours": hours,
        "price_ton": price_ton,
        "memo": memo,
        "status": "PENDING",
        "created_at": now_ts(),
    })

    msg = (
        f"🧾 <b>Invoice Created</b>\n\n"
        f"Token: <code>{escape_html(token_input)}</code>\n"
        f"Slot: <b>{slot_type}</b>\n"
        f"Duration: <b>{hours}h</b>\n"
        f"Price: <b>{price_ton} TON</b>\n\n"
        f"✅ Pay to wallet:\n<code>{RECEIVE_WALLET}</code>\n\n"
        f"⚠️ Send with memo/comment:\n<code>{memo}</code>\n\n"
        f"Then click <b>Verify Payment</b> ✅\n\n"
        f"⌛ Invoice expires in <b>{PENDING_EXPIRE_MIN} minutes</b>"
    )

    await q.edit_message_text(msg, parse_mode="HTML", reply_markup=kb_invoice(booking_id))
    return S_INVOICE

async def verify_payment(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data

    if data == "back_home":
        await safe_edit_message(q, "📈 SpyTON Trending Bot", reply_markup=kb_main())
        return ConversationHandler.END

    if not data.startswith("verify|"):
        return S_INVOICE

    booking_id = data.split("|", 1)[1]
    b = get_booking(booking_id)
    if not b:
        await safe_edit_message(q, "❌ Booking not found.")
        return ConversationHandler.END

    if b["status"] != "PENDING":
        await safe_edit_message(
            q,
            f"✅ This booking is already <b>{b['status']}</b>.",
            parse_mode="HTML",
            reply_markup=kb_main()
        )
        return ConversationHandler.END

    try:
        tx_hash = await asyncio.to_thread(find_payment_tx, RECEIVE_WALLET, TONAPI_KEY, b["price_ton"], b["memo"])
    except Exception as e:
        print('find_payment_tx error:', e)
        tx_hash = None
    if not tx_hash:
        await safe_edit_message(
            q,
            "❌ Payment not found yet.\n\n"
            "Make sure:\n"
            "✅ Correct amount\n"
            "✅ Correct memo/comment\n\n"
            "Try again in 30 seconds.",
            reply_markup=kb_invoice(booking_id),
            parse_mode="HTML"
        )
        return S_INVOICE

    start_at = now_ts()
    end_at = start_at + (int(b["hours"]) * 3600)

    try:
        update_booking_status(booking_id, "ACTIVE", start_at=start_at, end_at=end_at, tx_hash=tx_hash)
    except Exception as e:
        # Most common cause is a temporary sqlite lock; tell user to retry
        print("update_booking_status error:", e)
        await safe_edit_message(
            q,
            "❌ Bot busy (db). Please try again in 10 seconds.",
            reply_markup=kb_invoice(booking_id)
        )
        return S_INVOICE

    # Refresh the channel leaderboard immediately so the user sees it right away
    try:
        async with REFRESH_LOCK:
            await refresh_trending(context.application)
    except Exception as e:
        print("refresh_trending after payment failed:", e)

    # Post a one-time channel notification (like the docs example)
    try:
        chan = TRENDING_CHANNEL_USERNAME.replace("@", "").replace(" ", "").strip()
        trending_url = f"https://t.me/{chan}" if chan else ""
        b2 = get_booking(booking_id)
        await announce_trending_started(context.application, b2 or b, trending_url)
    except Exception as e:
        print("announce_trending_started failed:", e)

    await safe_edit_message(
        q,
        "✅ <b>Payment Verified!</b>\n\n"
        f"Your token is now <b>ACTIVE</b> on {TRENDING_CHANNEL_USERNAME} 🚀\n"
        "It will appear within the next refresh.",
        parse_mode="HTML",
        reply_markup=kb_main()
    )
    return ConversationHandler.END

async def ensure_trending_message(app_: Application):
    # Guard against races where two refresh tasks both try to create the first message.
    async with TRENDING_MSG_LOCK:
        msg_id = get_meta("trending_message_id")
        if msg_id and str(msg_id).isdigit():
            return int(msg_id)

        # If you want to re-use an existing channel message (e.g. a pinned post),
        # set LEADERBOARD_MESSAGE_ID in Secrets.
        if isinstance(LEADERBOARD_MESSAGE_ID, int) and LEADERBOARD_MESSAGE_ID > 0:
            set_meta("trending_message_id", str(LEADERBOARD_MESSAGE_ID))
            # Reset hash so first edit always happens
            set_meta("trending_last_hash", "")
            return int(LEADERBOARD_MESSAGE_ID)


        # Auto-reuse the currently pinned message if present (so we EDIT it instead of posting new ones).
        # This fixes "spam" where the bot keeps creating new leaderboard messages.
        try:
            chat = await app_.bot.get_chat(TRENDING_CHANNEL_ID)
            pinned = getattr(chat, "pinned_message", None)
            if pinned and getattr(pinned, "message_id", None):
                set_meta("trending_message_id", str(pinned.message_id))
                # Reset hash so first edit always happens
                set_meta("trending_last_hash", "")
                return int(pinned.message_id)
        except Exception:
            pass

        sent = await app_.bot.send_message(
            chat_id=TRENDING_CHANNEL_ID,
            text="📌 <b>SpyTON Trending</b>\n\nInitializing...",
            parse_mode="HTML",
            disable_web_page_preview=True,
            reply_markup=kb_channel()
        )
        set_meta("trending_message_id", str(sent.message_id))
        # Reset hash so first edit always happens
        set_meta("trending_last_hash", "")
        return sent.message_id

async def refresh_trending(app_: Application):
    # Expire slots/invoices first
    expire_active_bookings()
    expire_pending_bookings(PENDING_EXPIRE_MIN * 60)

    active = list_active_bookings()
    paid_top3 = [b for b in active if b["slot_type"] == "TOP3"]
    paid_top10 = [b for b in active if b["slot_type"] == "TOP10"]
    paid_any = [b for b in active if b["slot_type"] == "ANY"]

    # Fill organic slots (exclude paid tokens so they don't duplicate)
    paid_tokens = set([b["token_input"] for b in active])
    organic = await asyncio.to_thread(get_organic_top, ORGANIC_FILL_MAX, paid_tokens)

    chan = TRENDING_CHANNEL_USERNAME.replace("@", "").replace(" ", "").strip()
    trending_url = f"https://t.me/{chan}"

    text = await asyncio.to_thread(
        build_trending_message,
        paid_top3,
        paid_top10,
        paid_any,
        organic,
        trending_url,
        SUPPORT_USERNAME,
        BOOK_BOT_USERNAME,
        REFRESH_SECONDS,
        TONAPI_KEY,
        LEADERBOARD_TOP_N,
    )

    # If message didn't change, don't call edit (prevents duplicates + BadRequest: Message is not modified)
    new_hash = hashlib.md5(text.encode("utf-8")).hexdigest()
    last_hash = (get_meta("trending_last_hash") or "").strip()

    msg_id = await ensure_trending_message(app_)

    if last_hash == new_hash:
        return

    # Telegram message hard limit is 4096 characters
    if len(text) > 4096:
        text = text[:4000] + "\n\n⚠️ <i>List truncated (too many tokens).</i>"
    try:
        await app_.bot.edit_message_text(
            chat_id=TRENDING_CHANNEL_ID,
            message_id=msg_id,
            text=text,
            parse_mode="HTML",
            disable_web_page_preview=True,
            reply_markup=kb_channel()
        )
        set_meta("trending_last_hash", new_hash)

    except RetryAfter as e:
        # Flood control: wait and try once again
        await asyncio.sleep(int(getattr(e, "retry_after", 1)) + 1)
        try:
            await app_.bot.edit_message_text(
                chat_id=TRENDING_CHANNEL_ID,
                message_id=msg_id,
                text=text,
                parse_mode="HTML",
                disable_web_page_preview=True,
            reply_markup=kb_channel()
            )
            set_meta("trending_last_hash", new_hash)
        except Exception as e2:
            print("❌ refresh_trending retry failed:", e2)

    except BadRequest as e:
        # DON'T clear message id for harmless errors (this caused multiple 'initializing...' posts)
        msg = str(e).lower()

        if "message is not modified" in msg:
            set_meta("trending_last_hash", new_hash)
            return

        # If message was deleted / not found, recreate (rate-limited) to prevent spam.
        if ("message to edit not found" in msg) or ("message_id_invalid" in msg) or ("chat not found" in msg):
            # Prevent infinite re-creating every refresh if permissions or chat_id is wrong
            # (this is what causes "auto posting" spam).
            last = get_meta("trending_recreate_ts") or "0"
            try:
                last_ts = int(last)
            except Exception:
                last_ts = 0
            now = now_ts()
            if now - last_ts < 300:
                print("⚠️ recreate blocked (rate limit). Fix channel permissions / message id.")
                return

            set_meta("trending_recreate_ts", str(now))
            set_meta("trending_message_id", "")
            msg_id = await ensure_trending_message(app_)
            try:
                await app_.bot.edit_message_text(
                    chat_id=TRENDING_CHANNEL_ID,
                    message_id=msg_id,
                    text=text,
                    parse_mode="HTML",
                    disable_web_page_preview=True,
            reply_markup=kb_channel()
                )
                set_meta("trending_last_hash", new_hash)
            except Exception as e2:
                print("❌ recreate trending message failed:", e2)
            return

        print("❌ refresh_trending BadRequest:", e)

    except TelegramError as e:
        # Other Telegram errors: log only (do not spam new messages)
        print("❌ refresh_trending TelegramError:", e)

async def job_refresh(context: ContextTypes.DEFAULT_TYPE):
    async with REFRESH_LOCK:
        await refresh_trending(context.application)

async def posttrending(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    msg_id = await ensure_trending_message(context.application)
    await update.message.reply_text(f"✅ Trending message created: {msg_id}")

async def force_refresh(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    async with REFRESH_LOCK:
        await refresh_trending(context.application)
    await update.message.reply_text("✅ Refreshed.")


async def setmsg(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin: set the channel leaderboard message id manually (prevents duplicates)."""
    if not is_admin(update.effective_user.id):
        return
    if not context.args or not str(context.args[0]).isdigit():
        await update.message.reply_text('Usage: /setmsg <message_id>')
        return
    set_meta('trending_message_id', str(context.args[0]).strip())
    await update.message.reply_text(f"✅ Set trending_message_id = {context.args[0]}")

async def clearmessage(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin: clear stored message id so bot will create a fresh pinned message."""
    if not is_admin(update.effective_user.id):
        return
    set_meta('trending_message_id', '')
    set_meta('trending_last_hash', '')
    await update.message.reply_text('✅ Cleared stored message id + hash. Bot will create a new message on next refresh.')


async def setlinks(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin: update TG + Chart links for an existing token (useful for already-active bookings)."""
    if not is_admin(update.effective_user.id):
        return
    if not context.args or len(context.args) < 2:
        await update.message.reply_text(
            "Usage:\n/setlinks <token_address> <telegram_link_or_skip> [chart_link_or_skip]",
        )
        return
    token = (context.args[0] or "").strip()
    tg_raw = (context.args[1] or "").strip()
    chart_raw = (context.args[2] or "").strip() if len(context.args) >= 3 else "skip"

    tg = _normalize_tg_link(tg_raw)
    chart = _normalize_url(chart_raw)

    if tg_raw.lower() != "skip" and not tg:
        await update.message.reply_text("❌ Invalid TG link. Use https://t.me/... or 'skip'.")
        return
    if chart_raw.lower() != "skip" and not chart:
        await update.message.reply_text("❌ Invalid chart link. Use https://... or 'skip'.")
        return

    # If chart is skipped, try auto from token_card
    if not chart:
        try:
            info = await asyncio.to_thread(token_card, token, TONAPI_KEY)
            chart = (info.get("pairUrl") or "").strip()
        except Exception:
            chart = ""

    update_links_for_token(token, telegram_link=tg, chart_link=chart)
    await update.message.reply_text("✅ Links updated for token (ACTIVE/PENDING bookings).")

def build_app():
    application = Application.builder().token(BOT_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(on_main_buttons, pattern="^(book|mypending|back_home)$")],
        states={
            S_TOKEN: [MessageHandler(filters.TEXT & ~filters.COMMAND, token_received)],
            S_TG: [MessageHandler(filters.TEXT & ~filters.COMMAND, tg_received)],
            S_CHART: [MessageHandler(filters.TEXT & ~filters.COMMAND, chart_received)],
            S_SLOT: [CallbackQueryHandler(slot_chosen)],
            S_HOURS: [CallbackQueryHandler(hours_chosen)],
            S_INVOICE: [
                CallbackQueryHandler(verify_payment, pattern="^verify\\|"),
                CallbackQueryHandler(on_main_buttons, pattern="^back_home$")
            ],
        },
        fallbacks=[CommandHandler("start", start)],
        allow_reentry=True)

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("admin", admin))
    application.add_handler(CommandHandler("posttrending", posttrending))
    application.add_handler(CommandHandler("refresh", force_refresh))
    application.add_handler(CommandHandler("setmsg", setmsg))
    application.add_handler(CommandHandler("clearmessage", clearmessage))
    application.add_handler(CommandHandler("setlinks", setlinks))

    # Manual override commands (owner only)
    application.add_handler(CommandHandler("admin_addslot", admin_addslot))
    application.add_handler(CommandHandler("admin_forceslot", admin_forceslot))
    application.add_handler(CommandHandler("admin_addslot_at", admin_addslot_at))
    application.add_handler(CommandHandler("admin_extendslot", admin_extendslot))

    application.add_handler(conv)
    application.add_handler(CallbackQueryHandler(on_main_buttons))

    application.add_error_handler(error_handler)

    application.job_queue.run_repeating(job_refresh, interval=REFRESH_SECONDS, first=5)
    return application

if __name__ == "__main__":
    init_db()
    t = threading.Thread(target=run_web, daemon=True)
    t.start()

    bot_app = build_app()
    bot_app.run_polling(close_loop=False)