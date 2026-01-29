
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
import os

from flask import Flask
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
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
)

from tonapi import find_payment_tx
from ranking import build_trending_message
from tokeninfo import token_card
from organic_scanner import get_organic_top

S_TOKEN, S_SLOT, S_HOURS, S_INVOICE = range(4)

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
    # Railway provides PORT automatically. Replit often uses 8080.
    port = int(os.getenv("PORT", "8080"))
    app.run(host="0.0.0.0", port=port)

def is_admin(uid: int) -> bool:
    return uid == ADMIN_ID

def kb_main():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔥 Book Trending", callback_data="book")],
        [InlineKeyboardButton("📌 My Pending Payments", callback_data="mypending")],
        [InlineKeyboardButton("💬 Support", url=f"https://t.me/{SUPPORT_USERNAME.replace('@','')}")],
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

def kb_trending_channel():
    # Button shown on the pinned leaderboard message (channel)
    # Uses the bot username so users can book directly
    bb = BOOK_BOT_USERNAME.replace("@", "").strip()
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔥 Book Trending", url=f"https://t.me/{bb}")]
    ])


def escape_html(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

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
        "/refresh — force refresh now",
        parse_mode="HTML"
    )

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
        f"💦 Liquidity: <b>${info['liquidity']:,.0f}</b>\n\n"
        f"Now choose slot type:"
    )

    context.user_data["token_input"] = token_input
    await update.message.reply_text(preview, parse_mode="HTML", reply_markup=kb_slot())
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
        await q.edit_message_text("📈 SpyTON Trending Bot", reply_markup=kb_main())
        return ConversationHandler.END

    if not data.startswith("verify|"):
        return S_INVOICE

    booking_id = data.split("|", 1)[1]
    b = get_booking(booking_id)
    if not b:
        await q.edit_message_text("❌ Booking not found.")
        return ConversationHandler.END

    if b["status"] != "PENDING":
        await q.edit_message_text(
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
        await q.edit_message_text(
            "❌ Payment not found yet.\n\n"
            "Make sure:\n"
            "✅ Correct amount\n"
            "✅ Correct memo/comment\n\n"
            "Try again in 30 seconds.",
            reply_markup=kb_invoice(booking_id),
            parse_mode="HTML"
        )
        return S_INVOICE


    # Safety: if tier is somehow overbooked, do NOT activate.
    slot_type = b.get("slot_type", "")
    limit = SLOT_LIMIT.get(slot_type, 0)
    if limit and count_locked(slot_type) > limit:
        await q.edit_message_text(
            f"❌ <b>{slot_type}</b> is currently FULL.\n\n"
            "✅ Payment was found, but this tier has no free slot right now.\n"
            "Please contact admin/support to switch tier or arrange a refund.",
            parse_mode="HTML",
            reply_markup=kb_main()
        )
        return ConversationHandler.END

    start_at = now_ts()
    end_at = start_at + (int(b["hours"]) * 3600)

    update_booking_status(booking_id, "ACTIVE", start_at=start_at, end_at=end_at, tx_hash=tx_hash)

    await q.edit_message_text(
        "✅ <b>Payment Verified!</b>\n\n"
        f"Your token is now <b>ACTIVE</b> on {TRENDING_CHANNEL_USERNAME} 🚀\n"
        "It will appear within the next refresh.",
        parse_mode="HTML",
        reply_markup=kb_main()
    )
    return ConversationHandler.END

async def ensure_trending_message(app_: Application):
    msg_id = get_meta("trending_message_id")
    if msg_id:
        return int(msg_id)

    sent = await app_.bot.send_message(
        chat_id=TRENDING_CHANNEL_ID,
        text="📈 <b>SpyTON Trending (initializing...)</b>",
        parse_mode="HTML",
        disable_web_page_preview=True,
        reply_markup=kb_trending_channel()
    )
    set_meta("trending_message_id", str(sent.message_id))
    return sent.message_id

async def refresh_trending(app_: Application):
    expire_active_bookings()
    expire_pending_bookings(PENDING_EXPIRE_MIN * 60)

    active = list_active_bookings()
    paid_top3 = [b for b in active if b["slot_type"] == "TOP3"]
    paid_top10 = [b for b in active if b["slot_type"] == "TOP10"]
    paid_any = [b for b in active if b["slot_type"] == "ANY"]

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
        TONAPI_KEY,
        REFRESH_SECONDS,
    )

    msg_id = await ensure_trending_message(app_)
    try:
        await app_.bot.edit_message_text(
            chat_id=TRENDING_CHANNEL_ID,
            message_id=msg_id,
            text=text,
            parse_mode="HTML",
            disable_web_page_preview=True,
            reply_markup=kb_trending_channel()
        )
    except Exception as e:
        # Prevent spam: ONLY create a new message if the old one truly doesn't exist.
        # If the bot is missing "Edit messages" permission in the channel, editing will fail
        # and we MUST NOT keep sending new messages every refresh.
        err = str(e).lower()
        print("❌ edit_message_text failed:", e)

        # Common cases that mean the message is gone / invalid → create a fresh one once.
        not_found = ("message to edit not found" in err) or ("message_id_invalid" in err) or ("message identifier is not valid" in err)

        # Common cases that mean we just don't have permission to edit → stop spamming.
        no_rights = ("not enough rights" in err) or ("chat_admin_required" in err) or ("message can't be edited" in err) or ("forbidden" in err)

        if not_found:
            set_meta("trending_message_id", "")
            await ensure_trending_message(app_)
        elif no_rights:
            # Keep the existing message id; just skip updates until admin fixes permissions.
            # (Make the bot an ADMIN in the channel with "Edit messages" enabled.)
            pass
        else:
            # For all other errors (HTML parse, network, etc.) do not spam new messages.
            pass


async def job_refresh(context: ContextTypes.DEFAULT_TYPE):
    await refresh_trending(context.application)

async def posttrending(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    msg_id = await ensure_trending_message(context.application)
    await update.message.reply_text(f"✅ Trending message created: {msg_id}")

async def resettrending(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    set_meta("trending_message_id", "")
    msg_id = await ensure_trending_message(context.application)
    await update.message.reply_text(f"✅ Trending message reset. New message id: {msg_id}")

async def force_refresh(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return
    await refresh_trending(context.application)
    await update.message.reply_text("✅ Refreshed.")

def build_app():
    application = Application.builder().token(BOT_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[CallbackQueryHandler(on_main_buttons, pattern="^(book|mypending|back_home)$")],
        states={
            S_TOKEN: [MessageHandler(filters.TEXT & ~filters.COMMAND, token_received)],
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
    application.add_handler(CommandHandler("resettrending", resettrending))
    application.add_handler(CommandHandler("refresh", force_refresh))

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
