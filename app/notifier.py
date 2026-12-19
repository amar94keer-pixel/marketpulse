from __future__ import annotations

from typing import Any

import httpx

from app.config import settings


async def send_notification(channel: dict[str, Any], title: str, message: str, payload: dict[str, Any] | None = None) -> tuple[bool, str]:
    kind = (channel.get("kind") or "").lower()
    target_url = (channel.get("target_url") or "").strip()

    try:
        async with httpx.AsyncClient(timeout=settings.request_timeout_seconds) as client:
            if kind == "discord":
                if not target_url:
                    return False, "Missing Discord webhook URL"
                resp = await client.post(
                    target_url,
                    json={
                        "username": "MarketPulse",
                        "embeds": [
                            {
                                "title": title,
                                "description": message,
                                "color": 0x10B981,
                            }
                        ],
                    },
                )
                return (resp.status_code < 300, f"HTTP {resp.status_code}")

            if kind == "slack":
                if not target_url:
                    return False, "Missing Slack webhook URL"
                resp = await client.post(target_url, json={"text": f"*{title}*\n{message}"})
                return (resp.status_code < 300, f"HTTP {resp.status_code}")

            if kind == "telegram":
                bot_token = (channel.get("telegram_bot_token") or "").strip()
                chat_id = (channel.get("telegram_chat_id") or "").strip()
                if not bot_token or not chat_id:
                    return False, "Missing Telegram bot token or chat ID"
                url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
                resp = await client.post(
                    url,
                    json={"chat_id": chat_id, "text": f"{title}\n\n{message}"},
                )
                return (resp.status_code < 300, f"HTTP {resp.status_code}")

            if kind == "webhook":
                if not target_url:
                    return False, "Missing webhook URL"
                body = {"title": title, "message": message, "source": "marketpulse"}
                if payload:
                    body["data"] = payload
                resp = await client.post(target_url, json=body)
                return (resp.status_code < 300, f"HTTP {resp.status_code}")

            return False, f"Unsupported channel kind: {kind}"
    except Exception as exc:
        return False, str(exc)[:240]
