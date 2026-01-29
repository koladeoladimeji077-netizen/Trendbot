import time
from typing import List, Dict, Any, Tuple
from html import escape as html_escape

from tokeninfo import token_card

NUM_EMOJI = {
    1: "1️⃣", 2: "2️⃣", 3: "3️⃣", 4: "4️⃣", 5: "5️⃣",
    6: "6️⃣", 7: "7️⃣", 8: "8️⃣", 9: "9️⃣", 10: "🔟",
}

def fmt_usd(x: float) -> str:
    try:
        x = float(x)
    except Exception:
        x = 0.0
    if x >= 1_000_000_000:
        return f"${x/1_000_000_000:.2f}B"
    if x >= 1_000_000:
        return f"${x/1_000_000:.2f}M"
    if x >= 1_000:
        return f"${x/1_000:.2f}K"
    return f"${x:,.2f}"

def fmt_time_left(end_at: int) -> str:
    s = max(0, end_at - int(time.time()))
    h = s // 3600
    m = (s % 3600) // 60
    return f"{h}h {m}m"

def build_token_line(rank: int, token_addr: str, end_at: int, trending_url: str, info_cache: dict, tonapi_key: str):
    if token_addr not in info_cache:
        info_cache[token_addr] = token_card(token_addr, tonapi_key)
    info = info_cache[token_addr]

    num = NUM_EMOJI.get(rank, f"{rank}.")
    name = html_escape(info.get("name", "Unknown") or "Unknown")
    sym = html_escape(info.get("symbol", "???") or "???")

    price = float(info.get("price", 0) or 0)
    liq = float(info.get("liquidity", 0) or 0)
    vol = float(info.get("volume24h", 0) or 0)
    mc = float(info.get("fdv", 0) or 0)

    chart = info.get("pairUrl", "") or ""
    pool = chart

    links = []
    if chart:
        links.append(f"<a href='{chart}'>Chart</a>")
    links.append(f"<a href='{trending_url}'>Trending</a>")
    if pool:
        links.append(f"<a href='{pool}'>Pool</a>")
    link_row = " | ".join(links)

    return (
        f"{num} <b>{name}</b> ({sym})\n"
        f"💰 <b>${price:,.6f}</b>   💦 <b>{fmt_usd(liq)}</b>   📊 <b>{fmt_usd(vol)}</b>\n"
        f"🏷 MC: <b>{fmt_usd(mc)}</b>   ⏳ <b>{fmt_time_left(end_at)}</b>\n"
        f"{link_row}"
    )

def sort_by_volume(items: List[Dict[str, Any]], info_cache: dict, tonapi_key: str) -> List[Dict[str, Any]]:
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for it in items:
        token = it["token_input"]
        if token not in info_cache:
            info_cache[token] = token_card(token, tonapi_key)
        vol = float(info_cache[token].get("volume24h", 0) or 0)
        scored.append((vol, it))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [x[1] for x in scored]

def build_group(title: str, items: List[Dict[str, Any]], max_rank: int, trending_url: str, tonapi_key: str):
    lines = [f"🏆 <b>{title}</b>"]
    if not items:
        lines.append("— Empty")
        return "\n".join(lines)

    info_cache = {}
    items = sort_by_volume(items, info_cache, tonapi_key)

    r = 1
    for it in items:
        if r > max_rank:
            break
        token = it["token_input"]
        end_at = it["end_at"]
        lines.append("")
        lines.append(build_token_line(r, token, end_at, trending_url, info_cache, tonapi_key))
        r += 1
    return "\n".join(lines)

def build_trending_message(
    paid_top3: List[Dict[str, Any]],
    paid_top10: List[Dict[str, Any]],
    paid_any: List[Dict[str, Any]],
    organic: List[Dict[str, Any]],
    trending_url: str,
    support_username: str,
    book_bot_username: str,
    tonapi_key: str,
):
    msg = []
    msg.append("📈 <b>SpyTON Trending</b>\n")
    msg.append(f"🔥 Book Trending: <b>{html_escape(book_bot_username)}</b>")
    msg.append(f"💬 Support: <b>{html_escape(support_username)}</b>")
    msg.append("")

    msg.append(build_group("TOP 3 (PAID)", paid_top3, 3, trending_url, tonapi_key))
    msg.append("")
    msg.append(build_group("TOP 10 (PAID)", paid_top10, 10, trending_url, tonapi_key))
    msg.append("")
    msg.append(build_group("ANY AVAILABLE (PAID)", paid_any, 10, trending_url, tonapi_key))
    msg.append("")
    msg.append(build_group("ORGANIC (24H VOLUME)", organic, 10, trending_url, tonapi_key))

    msg.append("\n⚡ Rankings are based on <b>24H Volume</b> inside each section.")
    return "\n".join(msg)
