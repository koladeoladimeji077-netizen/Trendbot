import time
from typing import List, Dict, Any, Tuple
from html import escape as html_escape

from tokeninfo import token_card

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
    return f"${x:,.0f}"

def _time_left(end_at: int) -> str:
    s = max(0, end_at - int(time.time()))
    h = s // 3600
    m = (s % 3600) // 60
    if h <= 0 and m <= 0:
        return "0m"
    if h <= 0:
        return f"{m}m"
    return f"{h}h {m}m"

def _rank_prefix(rank: int) -> str:
    """Compact rank prefix like the clean numbered style in the screenshot (no boxes)."""
    nums = {
        1: "1️⃣",
        2: "2️⃣",
        3: "3️⃣",
        4: "4️⃣",
        5: "5️⃣",
        6: "6️⃣",
        7: "7️⃣",
        8: "8️⃣",
        9: "9️⃣",
        10: "🔟",
    }
    return nums.get(rank, f"{rank}.")


def _score_volume(item: Dict[str, Any], info_cache: dict, tonapi_key: str) -> float:
    token = item.get("token_input") or ""
    if token and token not in info_cache:
        info_cache[token] = token_card(token, tonapi_key)
    info = info_cache.get(token, {}) or {}
    return float(info.get("volume24h", item.get("volume24h", 0) or 0) or 0)

def _sort_by_volume(items: List[Dict[str, Any]], info_cache: dict, tonapi_key: str) -> List[Dict[str, Any]]:
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for it in items:
        scored.append((_score_volume(it, info_cache, tonapi_key), it))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [x[1] for x in scored]

def _append_unique(dst: List[Dict[str, Any]], src: List[Dict[str, Any]], seen_tokens: set, limit: int):
    for it in src:
        if len(dst) >= limit:
            return
        token = it.get("token_input") or ""
        if not token or token in seen_tokens:
            continue
        seen_tokens.add(token)
        dst.append(it)

def build_trending_message(
    paid_top3: List[Dict[str, Any]],
    paid_top10: List[Dict[str, Any]],
    paid_any: List[Dict[str, Any]],
    organic: List[Dict[str, Any]],
    trending_url: str,
    support_username: str,
    book_bot_username: str,
    refresh_seconds: int,
    tonapi_key: str,
    top_n: int = 10,
):
    # Build a single 1..N leaderboard with separators at 3 and 10 (like the reference screenshot).
    info_cache: dict = {}

    try:
        top_n = int(top_n)
    except Exception:
        top_n = 10
    if top_n <= 0:
        top_n = 10
    # Hard-cap to keep message compact and avoid Telegram length issues.
    if top_n > 30:
        top_n = 30

    paid_top3 = _sort_by_volume(paid_top3, info_cache, tonapi_key)
    paid_top10 = _sort_by_volume(paid_top10, info_cache, tonapi_key)
    paid_any  = _sort_by_volume(paid_any,  info_cache, tonapi_key)
    organic   = _sort_by_volume(organic,   info_cache, tonapi_key)

    # --- Fixed slot support ---
    # If a booking has slot_no (1..top_n), place it at that exact rank.
    fixed_slots: dict[int, Dict[str, Any]] = {}
    for it in (paid_top3 + paid_top10 + paid_any):
        try:
            sn = int(it.get("slot_no") or 0)
        except Exception:
            sn = 0
        if 1 <= sn <= top_n:
            # If conflict, prefer the newest start_at (admin should avoid conflicts anyway).
            prev = fixed_slots.get(sn)
            if not prev or int(it.get("start_at") or 0) >= int(prev.get("start_at") or 0):
                fixed_slots[sn] = it

    ordered: List[Dict[str, Any]] = []
    seen = set()

    # Pre-fill fixed slots into an array so we can fill remaining positions cleanly.
    final_slots: List[Dict[str, Any] | None] = [None] * top_n
    for sn, it in fixed_slots.items():
        token = it.get("token_input") or ""
        if not token:
            continue
        final_slots[sn - 1] = it
        seen.add(token)

    # Build a candidate stream in the same priority order as before.
    candidates: List[Dict[str, Any]] = []
    _append_unique(candidates, paid_top3, set(), 10_000)
    _append_unique(candidates, paid_top10, set([c.get("token_input") for c in candidates]), 10_000)
    _append_unique(candidates, paid_any, set([c.get("token_input") for c in candidates]), 10_000)
    _append_unique(candidates, organic, set([c.get("token_input") for c in candidates]), 10_000)

    # Fill empty slots sequentially.
    ci = 0
    for i in range(top_n):
        if final_slots[i] is not None:
            continue
        while ci < len(candidates):
            it = candidates[ci]
            ci += 1
            token = it.get("token_input") or ""
            if not token or token in seen:
                continue
            # Respect fixed slots: if item has slot_no, skip here (it will be handled already).
            try:
                sn = int(it.get("slot_no") or 0)
            except Exception:
                sn = 0
            if 1 <= sn <= top_n:
                continue
            final_slots[i] = it
            seen.add(token)
            break

    # Convert to ordered list (drop Nones)
    ordered = [it for it in final_slots if it is not None]

    # Header (channel name + handle link)
    lines: List[str] = []
    lines.append("<b>SpyTON Trending</b>")
    handle = (trending_url.rsplit('/', 1)[-1] or '').strip()
    if handle and not handle.startswith('@'):
        handle = '@' + handle
    lines.append(f"🔴 <a href='{html_escape(trending_url)}'>{html_escape(handle) if handle else html_escape(trending_url)}</a>")
    lines.append("")

    # Separator line similar to the screenshot (keeps message short)
    sep = "------------------------------"

    max_rank = min(top_n, len(ordered))
    for i in range(max_rank):
        rank = i + 1
        it = ordered[i]
        token = it.get("token_input") or ""
        if token not in info_cache:
            info_cache[token] = token_card(token, tonapi_key)
        info = info_cache.get(token, {}) or {}

        sym = html_escape(info.get("symbol", "???") or "???")
        prefix = _rank_prefix(rank)
        # The reference uses simple symbol + % change.
        chg = float(info.get("change24h", 0) or 0)
        # Match compact style like “-6%” / “+2%”
        chg_txt = f"{chg:+.0f}%" if abs(chg) >= 1 else f"{chg:+.1f}%"
        # Use regular weight for % (Telegram doesn't support colors; keep it clean)
        # Links: token (Chart) + TG (if provided). Token's chart link falls back to Dexscreener pairUrl.
        chart_url = (it.get("chart_link") or "").strip() or (info.get("pairUrl") or "").strip()
        tg_url = (it.get("telegram_link") or "").strip()

        # Make $SYMBOL clickable to Chart when available.
        if chart_url:
            sym_html = f"<a href='{html_escape(chart_url)}'><b>${sym}</b></a>"
        else:
            sym_html = f"<b>${sym}</b>"

        # Keep each token on ONE line so the leaderboard is not too long.
        # Show a compact Chart link, and show TG link ONLY when it exists (paid tokens).
        links_inline = []
        if chart_url:
            links_inline.append(f"<a href='{html_escape(chart_url)}'>Chart</a>")
        if tg_url:
            links_inline.append(f"<a href='{html_escape(tg_url)}'>TG</a>")
        links_txt = " | ".join(links_inline)
        links_txt = f" {links_txt}" if links_txt else ""
        lines.append(f"{prefix} - {sym_html} | {html_escape(chg_txt)}{links_txt}")

        # Only one separator after top-3 (the screenshot style)
        if rank == 3:
            lines.append(sep)

    if max_rank == 0:
        lines.append("No tokens yet.")

    lines.append("")
    # Footer (like screenshot)
    bot_u = html_escape(book_bot_username)
    try:
        rs = int(refresh_seconds)
    except Exception:
        rs = 10
    # Match the “every 10 seconds” footer style in the reference
    lines.append(f"ℹ️ Trending data is automatically updated by {bot_u} every {rs} seconds")
    lines.append(f"💬 Support: <b>{html_escape(support_username)}</b>")
    return "\n".join(lines)