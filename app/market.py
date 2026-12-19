from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import settings

# Common ticker -> CoinGecko ID map for zero-config crypto lookups
COINGECKO_IDS: dict[str, str] = {
    "BTC": "bitcoin",
    "ETH": "ethereum",
    "SOL": "solana",
    "BNB": "binancecoin",
    "XRP": "ripple",
    "ADA": "cardano",
    "DOGE": "dogecoin",
    "AVAX": "avalanche-2",
    "DOT": "polkadot",
    "LINK": "chainlink",
    "MATIC": "matic-network",
    "POL": "polygon-ecosystem-token",
    "LTC": "litecoin",
    "UNI": "uniswap",
    "ARB": "arbitrum",
    "OP": "optimism",
    "SUI": "sui",
    "NEAR": "near",
    "TRX": "tron",
    "SHIB": "shiba-inu",
}


@dataclass
class Quote:
    symbol: str
    asset_type: str
    price: float
    change_24h: float | None
    rsi_14: float | None
    source: str
    fetched_at: float


_quote_cache: dict[tuple[str, str], Quote] = {}
_CACHE_TTL_SECONDS = 30.0


def compute_rsi(closes: list[float], period: int = 14) -> float | None:
    if len(closes) < period + 1:
        return None
    gains = 0.0
    losses = 0.0
    for i in range(1, period + 1):
        delta = closes[i] - closes[i - 1]
        if delta >= 0:
            gains += delta
        else:
            losses += -delta
    avg_gain = gains / period
    avg_loss = losses / period
    for i in range(period + 1, len(closes)):
        delta = closes[i] - closes[i - 1]
        gain = delta if delta > 0 else 0.0
        loss = -delta if delta < 0 else 0.0
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


async def _fetch_yahoo_chart(client: httpx.AsyncClient, yahoo_symbol: str, asset_type: str, display_symbol: str) -> Quote:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_symbol}"
    params = {"interval": "1h", "range": "7d"}
    headers = {"User-Agent": "MarketPulse/1.0 (self-hosted alert hub)"}
    resp = await client.get(url, params=params, headers=headers)
    resp.raise_for_status()
    data: dict[str, Any] = resp.json()
    results = data.get("chart", {}).get("result") or []
    if not results:
        raise ValueError(f"No market data returned for {display_symbol}")
    result = results[0]
    meta = result.get("meta") or {}
    price = meta.get("regularMarketPrice")
    prev_close = meta.get("chartPreviousClose") or meta.get("previousClose")
    quote_block = (result.get("indicators", {}).get("quote") or [{}])[0]
    raw_closes = quote_block.get("close") or []
    closes = [float(c) for c in raw_closes if c is not None]

    if price is None:
        if not closes:
            raise ValueError(f"Missing price for {display_symbol}")
        price = closes[-1]
    price_f = float(price)

    change_24h: float | None = None
    if prev_close:
        prev_f = float(prev_close)
        if prev_f > 0:
            change_24h = round(((price_f - prev_f) / prev_f) * 100.0, 2)
    elif len(closes) >= 25 and closes[-25] > 0:
        change_24h = round(((price_f - closes[-25]) / closes[-25]) * 100.0, 2)

    rsi = compute_rsi(closes, 14)
    return Quote(
        symbol=display_symbol.upper(),
        asset_type=asset_type,
        price=round(price_f, 6 if price_f < 1 else 2),
        change_24h=change_24h,
        rsi_14=rsi,
        source="yahoo_finance",
        fetched_at=time.time(),
    )


async def _fetch_coingecko_simple(client: httpx.AsyncClient, symbol: str) -> Quote:
    sym = symbol.upper()
    cg_id = COINGECKO_IDS.get(sym, sym.lower())
    url = "https://api.coingecko.com/api/v3/simple/price"
    params = {"ids": cg_id, "vs_currencies": "usd", "include_24hr_change": "true"}
    resp = await client.get(url, params=params)
    resp.raise_for_status()
    data = resp.json()
    if cg_id not in data or "usd" not in data[cg_id]:
        raise ValueError(f"Crypto symbol '{sym}' not found on CoinGecko")
    entry = data[cg_id]
    price_f = float(entry["usd"])
    chg = entry.get("usd_24h_change")
    return Quote(
        symbol=sym,
        asset_type="crypto",
        price=round(price_f, 6 if price_f < 1 else 2),
        change_24h=round(float(chg), 2) if chg is not None else None,
        rsi_14=None,
        source="coingecko",
        fetched_at=time.time(),
    )


async def fetch_quote(symbol: str, asset_type: str = "stock", force: bool = False) -> Quote:
    sym = symbol.upper().strip()
    atype = "crypto" if asset_type == "crypto" else "stock"
    key = (sym, atype)
    now = time.time()
    cached = _quote_cache.get(key)
    if not force and cached and (now - cached.fetched_at) < _CACHE_TTL_SECONDS:
        return cached

    async with httpx.AsyncClient(timeout=settings.request_timeout_seconds) as client:
        if atype == "crypto":
            # Prefer Yahoo Finance {SYM}-USD so we also get hourly closes for RSI(14),
            # falling back to CoinGecko simple price if Yahoo fails.
            try:
                quote = await _fetch_yahoo_chart(client, f"{sym}-USD", "crypto", sym)
            except Exception:
                quote = await _fetch_coingecko_simple(client, sym)
        else:
            quote = await _fetch_yahoo_chart(client, sym, "stock", sym)

    _quote_cache[key] = quote
    return quote
