import requests
from typing import Dict, Any
from urllib.parse import urlparse

DEX_TOKEN_PAIRS = "https://api.dexscreener.com/token-pairs/v1/ton/"
DEX_PAIR = "https://api.dexscreener.com/latest/dex/pairs/ton/"

TONAPI_BASE = "https://tonapi.io"

def safe_float(x, default=0.0) -> float:
    try:
        return float(x)
    except Exception:
        return default

def normalize_input(s: str) -> str:
    s = (s or "").strip()
    if s.startswith("http://") or s.startswith("https://"):
        try:
            u = urlparse(s)
            parts = [p for p in u.path.split("/") if p]
            if parts:
                s = parts[-1]
        except Exception:
            pass
    return s.replace(" ", "").strip()

def dex_get_best_pair_by_token(token_addr: str) -> Dict[str, Any]:
    token_addr = normalize_input(token_addr)
    if len(token_addr) < 20:
        return {}
    try:
        r = requests.get(DEX_TOKEN_PAIRS + token_addr, timeout=12)
        if r.status_code != 200:
            return {}
        pairs = r.json() or []
        if not isinstance(pairs, list) or not pairs:
            return {}
        pairs.sort(key=lambda p: safe_float((p.get("liquidity") or {}).get("usd", 0)), reverse=True)
        return pairs[0] or {}
    except Exception:
        return {}

def dex_get_pair_by_pairid(pair_id: str) -> Dict[str, Any]:
    pair_id = normalize_input(pair_id)
    if len(pair_id) < 15:
        return {}
    try:
        r = requests.get(DEX_PAIR + pair_id, timeout=12)
        if r.status_code != 200:
            return {}
        data = r.json() or {}
        pairs = data.get("pairs") or []
        if not pairs:
            return {}
        return pairs[0] or {}
    except Exception:
        return {}

def tonapi_jetton_info(token_addr: str, tonapi_key: str = "") -> Dict[str, Any]:
    token_addr = normalize_input(token_addr)
    if len(token_addr) < 20:
        return {}
    try:
        url = f"{TONAPI_BASE}/v2/jettons/{token_addr}"
        headers = {}
        if tonapi_key:
            headers["Authorization"] = f"Bearer {tonapi_key}"
        r = requests.get(url, headers=headers, timeout=12)
        if r.status_code != 200:
            return {}
        return r.json() or {}
    except Exception:
        return {}

def token_card(token_addr: str, tonapi_key: str = "") -> Dict[str, Any]:
    token_addr = normalize_input(token_addr)

    p = dex_get_best_pair_by_token(token_addr)
    if not p:
        p = dex_get_pair_by_pairid(token_addr)

    if p:
        base = p.get("baseToken") or {}
        name = base.get("name") or "Unknown"
        symbol = base.get("symbol") or "???"

        price = safe_float(p.get("priceUsd", 0))
        liq = safe_float((p.get("liquidity") or {}).get("usd", 0))
        vol = safe_float((p.get("volume") or {}).get("h24", 0))
        fdv = safe_float(p.get("fdv", 0))
        chg24 = safe_float(((p.get("priceChange") or {}) if isinstance(p.get("priceChange"), dict) else {}).get("h24", 0))

        pair_url = p.get("url") or ""
        dex_id = p.get("dexId") or ""

        return {
            "ok": True,
            "name": name,
            "symbol": symbol,
            "price": price,
            "liquidity": liq,
            "volume24h": vol,
            "fdv": fdv,
            "change24h": chg24,
            "pairUrl": pair_url,
            "dexId": dex_id,
        }

    info = tonapi_jetton_info(token_addr, tonapi_key)
    meta = (info.get("metadata") or {}) if isinstance(info, dict) else {}

    name = meta.get("name") or info.get("name") or "Unknown"
    symbol = meta.get("symbol") or info.get("symbol") or "???"

    return {
        "ok": True if (name != "Unknown" or symbol != "???") else False,
        "name": name,
        "symbol": symbol,
        "price": 0.0,
        "liquidity": 0.0,
        "volume24h": 0.0,
        "fdv": 0.0,
        "change24h": 0.0,
        "pairUrl": "",
        "dexId": "",
    }
