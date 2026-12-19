# MarketPulse — Self-Hosted Stock & Crypto Alert Hub

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/deploy/marketpulse)

Deploy a lightweight, zero-config **stock, ETF, and crypto price alert hub** with a built-in dark web dashboard, PostgreSQL persistence, background RSI(14)/price monitoring, and instant notifications to **Discord, Slack, Telegram, or any webhook**.

No API keys are required to boot — MarketPulse uses public market feeds out of the box and comes pre-seeded with example watchlist rules so you can see live data immediately.

## What's Included

- **MarketPulse Web + Alert Engine** (`FastAPI` + `uvicorn` + `asyncio` scheduler)
  - Clean single-page dark dashboard (zero frontend build step, zero external CDN dependencies)
  - Rule types: `price_above`, `price_below`, `pct_change_24h`, `rsi_above`, `rsi_below`
  - Smart cooldown windows to prevent alert spam
  - Full REST API (`/api/alerts`, `/api/channels`, `/api/events`, `/api/quote/{symbol}`, `/api/check-now`)
  - Built-in `/health` endpoint for Railway health checks
- **PostgreSQL Database**
  - Stores alert rules, notification channels, latest market snapshots, and delivery history
  - Automatically falls back to SQLite when `DATABASE_URL` is not set (handy for local testing)

## Environment Variables

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `DATABASE_URL` | Yes (on Railway) | SQLite fallback | Auto-wired from Railway Postgres (`${{Postgres.DATABASE_URL}}`) |
| `CHECK_INTERVAL_SECONDS` | No | `60` | Seconds between automated market check cycles (min `15`) |
| `ADMIN_API_KEY` | No | *(empty)* | Optional secret key to protect write endpoints via `X-API-Key` |
| `DEFAULT_WEBHOOK_URL` | No | *(empty)* | Optional Discord/Slack/generic webhook URL seeded on first boot |
| `SEED_DEFAULTS` | No | `true` | Seeds 4 sample alerts (`BTC`, `ETH`, `AAPL`, `NVDA`) on an empty database |
| `PORT` | No | `8000` | Injected automatically by Railway |

## Setting Up Notification Channels

Add channels right inside the dashboard (and click **Test** to verify delivery):

1. **Discord:** Channel Settings → Integrations → Webhooks → Copy Webhook URL.
2. **Slack:** Create an Incoming Webhook app and paste the `https://hooks.slack.com/services/...` URL.
3. **Telegram:** Message `@BotFather` for a Bot Token and grab your Chat ID (e.g., via `@userinfobot`).
4. **Generic Webhook:** Any `http(s)://` endpoint that accepts JSON `POST` payloads containing `{ title, message, source, data }`.

## API Quick Start

```bash
# Health check
curl https://<your-app>.up.railway.app/health

# Live quote
curl "https://<your-app>.up.railway.app/api/quote/BTC?asset_type=crypto"

# Trigger an immediate check cycle
curl -X POST https://<your-app>.up.railway.app/api/check-now
```

If `ADMIN_API_KEY` is configured, pass `-H "X-API-Key: <your-key>"` on mutating requests (`POST`, `PATCH`, `DELETE`).

## License

MIT
