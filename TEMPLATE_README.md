# Deploy and Host MarketPulse on Railway

MarketPulse is a self-hosted stock, ETF, and crypto price alert hub with a built-in dark web dashboard, PostgreSQL persistence, RSI(14) technical monitoring, and instant notifications to Discord, Slack, Telegram, or any webhook.

## About Hosting MarketPulse

Hosting MarketPulse on Railway gives you an always-on market watcher backed by a managed PostgreSQL database. It runs a lightweight FastAPI server with an embedded async background scheduler that fetches live quotes from public market feeds (Yahoo Finance with CoinGecko fallback for crypto), evaluates price, 24h percentage change, and RSI(14) rules, stores alert history, and delivers notifications with configurable cooldown windows. No external API keys or Redis workers are required to boot.

## Common Use Cases

- **Breakout & Pullback Alerts:** Get notified in Discord, Slack, or Telegram the moment stocks (`AAPL`, `NVDA`, `MSFT`) or crypto (`BTC`, `ETH`, `SOL`) cross your target price levels.
- **Momentum & RSI(14) Monitoring:** Track overbought (`RSI >= 70`) or oversold (`RSI <= 30`) setups and large 24h percentage moves without watching charts all day.
- **Automated Trading Webhooks:** Forward structured JSON alert payloads to custom bots, automation workflows, or logging endpoints.

## Dependencies for MarketPulse Hosting

- **MarketPulse App (`ghcr.io/amar94keer-pixel/marketpulse:latest`):** FastAPI web dashboard, REST API, and background alert evaluation engine.
- **PostgreSQL:** Managed database storing alert rules, notification channels, latest price snapshots, and delivery history.

### Deployment Dependencies

- [MarketPulse GitHub Repository](https://github.com/amar94keer-pixel/marketpulse) (MIT Licensed)
- [Railway PostgreSQL Plugin](https://docs.railway.com/databases/postgresql)

## Why Deploy MarketPulse on Railway?

Railway is a singular platform to deploy your infrastructure stack. Railway will host your infrastructure so you don't have to deal with configuration, while allowing you to vertically and horizontally scale it.

By deploying MarketPulse on Railway, you are one step closer to supporting a complete full-stack application with minimal burden. Host your servers, databases, AI agents, and more on Railway.
