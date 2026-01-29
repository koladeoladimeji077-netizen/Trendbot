import time
import requests
from typing import List, Dict, Any, Set

DEX_SEARCH = "https://api.dexscreener.com/latest/dex/search?q="

_CACHE = {"ts": 0, "tokens": []}

def _safe_float(x, default=0.0) -> float:
    try:
        return float(x)
    except Exception:
        return default

def scan_ton_candidates() -> List[Dict[str, Any]]:
    queries = ["ton", "stonfi", "dedust", "ton/usdt", "ton/usdc", "blum", "meme"]
    seen: Set[str] = set()
    out: List[Dict[str, Any]] = []

    for q in queries:
        try:
            r = requests.get(DEX_SEARCH + q, timeout=12)
            if r.status_code != 200:
                continue
            data = r.json()
            pairs = data.get("pairs") or []
            for p in pairs:
                if (p.get("chainId") or "").lower() != "ton":
                    continue
                base = p.get("baseToken") or {}
                addr = (base.get("address") or "").strip()
                if not addr or addr in seen:
                    continue

                vol24 = _safe_float((p.get("volume") or {}).get("h24", 0))
                liq = _safe_float((p.get("liquidity") or {}).get("usd", 0))

                seen.add(addr)
                out.append({
                    "token_input": addr,
                    "end_at": int(time.time()) + 7200,
                    "volume24h": vol24,
                    "liquidity": liq,
                })
        except Exception:
            continue

    out.sort(key=lambda x: x["volume24h"], reverse=True)
    return out

def get_organic_top(max_n: int, exclude_tokens: Set[str]) -> List[Dict[str, Any]]:
    now = int(time.time())
    if now - _CACHE["ts"] > 60 or not _CACHE["tokens"]:
        _CACHE["tokens"] = scan_ton_candidates()
        _CACHE["ts"] = now

    organic = []
    for t in _CACHE["tokens"]:
        if t["token_input"] in exclude_tokens:
            continue
        organic.append(t)
        if len(organic) >= max_n:
            break
    return organic
