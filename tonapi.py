import requests

TONAPI_BASE = "https://tonapi.io"

def to_nano(ton: float) -> int:
    return int(float(ton) * 1_000_000_000)

def fetch_wallet_txs(wallet: str, tonapi_key: str, limit: int = 25):
    url = f"{TONAPI_BASE}/v2/blockchain/accounts/{wallet}/transactions?limit={limit}"
    headers = {}
    if tonapi_key:
        headers["Authorization"] = f"Bearer {tonapi_key}"
    r = requests.get(url, headers=headers, timeout=15)
    r.raise_for_status()
    return r.json()

def find_payment_tx(wallet: str, tonapi_key: str, required_ton: float, memo: str):
    """Find inbound tx >= required_ton with comment containing memo"""
    data = fetch_wallet_txs(wallet, tonapi_key, limit=25)
    required = to_nano(required_ton)

    for tx in data.get("transactions", []) or []:
        in_msg = tx.get("in_msg") or {}
        value = int(in_msg.get("value", 0) or 0)

        comment = ""
        decoded = in_msg.get("decoded_body") or {}
        if isinstance(decoded, dict):
            comment = decoded.get("text", "") or ""

        if memo and memo in comment and value >= required:
            return tx.get("hash") or (tx.get("transaction_id") or {}).get("hash") or "FOUND"

    return None
