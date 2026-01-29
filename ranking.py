import time
from typing import List, Dict, Any, Tuple
from html import escape as html_escape

from tokeninfo import token_card

def fmt_change(x: float) -> str:
    try:
        x = float(x)
    except Exception:
        x = 0.0
    # show sign like +2% / -6%
    sign = "+" if x > 0 else ""
    return f"{sign}{x:.0f}%"

def _pick_sorted(items: List[Dict[str, Any]], info_cache: dict, tonapi_key: str, limit: int) -> List[Dict[str, Any]]:
    """Sort by 24h volume (desc) using tokeninfo cache; return up to limit."""
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for it in items:
        token = it["token_input"]
        if token not in info_cache:
            info_cache[token] = token_card(token, tonapi_key)
        vol = float(info_cache[token].get("volume24h", 0) or 0)
        scored.append((vol, it))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [x[1] for x in scored[:limit]]

def _badge(rank: int) -> str:
    # approximate the red/gray/green number blocks from your reference screenshot
    if rank <= 3:
        return "🟥"
    if rank <= 10:
        return "⬛️"
    return "🟩"

def _line(rank: int, token_addr: str, info_cache: dict, tonapi_key: str) -> str:
    if token_addr not in info_cache:
        info_cache[token_addr] = token_card(token_addr, tonapi_key)
    info = info_cache[token_addr]

    sym = html_escape(info.get("symbol", "???") or "???")
    chg = float(info.get("change24h", 0) or 0)

    return f"{_badge(rank)}<b>{rank}</b> - <b>${sym}</b>  <b>{fmt_change(chg)}</b>"

def build_trending_message(
    paid_top3: List[Dict[str, Any]],
    paid_top10: List[Dict[str, Any]],
    paid_any: List[Dict[str, Any]],
    organic: List[Dict[str, Any]],
    trending_url: str,
    support_username: str,
    book_bot_username: str,
    tonapi_key: str,
    refresh_seconds: int = 10,
) -> str:
    """
    Output format inspired by your screenshot:
    - ranks 1–3 (red)
    - ranks 4–10 (gray)
    - ranks 11–15 (green)
    """
    info_cache: Dict[str, Any] = {}

    # 1–3 from TOP3 paid
    top3_sorted = _pick_sorted(paid_top3, info_cache, tonapi_key, limit=3)
    top3_tokens = [b["token_input"] for b in top3_sorted]

    # 4–10 from TOP10 + ANY paid, excluding TOP3 tokens
    paid_pool = [b for b in (paid_top10 + paid_any) if b["token_input"] not in set(top3_tokens)]
    mid_sorted = _pick_sorted(paid_pool, info_cache, tonapi_key, limit=7)
    mid_tokens = [b["token_input"] for b in mid_sorted]

    # 11–15 from organic, excluding paid tokens
    paid_all = set(top3_tokens + mid_tokens)
    org_pool = [b for b in organic if b.get("token_input") not in paid_all]
    org_sorted = _pick_sorted(org_pool, info_cache, tonapi_key, limit=5)
    org_tokens = [b["token_input"] for b in org_sorted]

    lines: List[str] = []
    lines.append(f"<b>SpyTON Trending</b>")
    lines.append(f"🔴 <a href='{trending_url}'>@{html_escape(trending_url.split('/')[-1])}</a>")
    lines.append("")

    # ranks
    rank = 1
    for t in top3_tokens:
        lines.append(_line(rank, t, info_cache, tonapi_key))
        rank += 1

    lines.append("────────────")

    for t in mid_tokens:
        lines.append(_line(rank, t, info_cache, tonapi_key))
        rank += 1

    lines.append("────────────")

    for t in org_tokens:
        lines.append(_line(rank, t, info_cache, tonapi_key))
        rank += 1

    lines.append("")
    lines.append(
        f"ℹ️ Trending data is automatically updated by <b>{html_escape(book_bot_username)}</b> every <b>{int(refresh_seconds)}</b> seconds"
    )

    return "\n".join(lines)
