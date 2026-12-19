from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from app import __version__, db
from app.config import settings
from app.market import fetch_quote
from app.notifier import send_notification

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("marketpulse")

STATIC_DIR = Path(__file__).parent / "static"

_scheduler_task: asyncio.Task[None] | None = None
_last_cycle_at: str | None = None
_last_cycle_summary: dict[str, Any] = {}
_cycle_lock = asyncio.Lock()


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _evaluate_rule(condition: str, threshold: float, price: float, change_24h: float | None, rsi_14: float | None) -> tuple[bool, float | None, str]:
    if condition == "price_above":
        return price >= threshold, price, f"Price ${price:,.2f} >= ${threshold:,.2f}"
    if condition == "price_below":
        return price <= threshold, price, f"Price ${price:,.2f} <= ${threshold:,.2f}"
    if condition == "pct_change_24h":
        if change_24h is None:
            return False, None, "24h change unavailable"
        hit = abs(change_24h) >= abs(threshold)
        return hit, change_24h, f"24h change {change_24h:+.2f}% reached ±{abs(threshold):.2f}%"
    if condition == "rsi_above":
        if rsi_14 is None:
            return False, None, "RSI(14) unavailable"
        return rsi_14 >= threshold, rsi_14, f"RSI(14) {rsi_14:.1f} >= {threshold:.1f}"
    if condition == "rsi_below":
        if rsi_14 is None:
            return False, None, "RSI(14) unavailable"
        return rsi_14 <= threshold, rsi_14, f"RSI(14) {rsi_14:.1f} <= {threshold:.1f}"
    return False, None, f"Unknown condition: {condition}"


async def run_check_cycle(force_quote: bool = False) -> dict[str, Any]:
    global _last_cycle_at, _last_cycle_summary
    async with _cycle_lock:
        alerts = db.list_alerts()
        checked = 0
        triggered = 0
        errors = 0
        now_dt = datetime.now(timezone.utc)

        for alert in alerts:
            if not alert.get("enabled"):
                continue
            checked += 1
            aid = int(alert["id"])
            sym = alert["symbol"]
            atype = alert.get("asset_type", "stock")
            try:
                quote = await fetch_quote(sym, atype, force=force_quote)
            except Exception as exc:
                errors += 1
                db.update_alert_snapshot(
                    aid,
                    last_price=alert.get("last_price"),
                    last_change_24h=alert.get("last_change_24h"),
                    last_rsi=alert.get("last_rsi"),
                    last_error=str(exc)[:200],
                    triggered=False,
                )
                continue

            hit, observed, reason = _evaluate_rule(
                alert["condition"],
                float(alert["threshold"]),
                quote.price,
                quote.change_24h,
                quote.rsi_14,
            )

            in_cooldown = False
            last_trig = _parse_iso(alert.get("last_triggered_at"))
            cooldown_min = int(alert.get("cooldown_minutes") or 0)
            if last_trig and cooldown_min > 0:
                elapsed_min = (now_dt - last_trig).total_seconds() / 60.0
                if elapsed_min < cooldown_min:
                    in_cooldown = True

            if hit and not in_cooldown and observed is not None:
                triggered += 1
                title = f"MarketPulse Alert: {sym} ({alert['condition']})"
                note = alert.get("note") or ""
                chg_str = f"{quote.change_24h:+.2f}%" if quote.change_24h is not None else "n/a"
                rsi_str = f"{quote.rsi_14:.1f}" if quote.rsi_14 is not None else "n/a"
                msg = (
                    f"{reason}\n"
                    f"Price: ${quote.price:,.2f} | 24h: {chg_str} | RSI(14): {rsi_str}"
                    + (f"\nNote: {note}" if note else "")
                )

                channel_name = "Log only"
                delivered = False
                delivery_status = "no channel configured"
                if alert.get("channel_id"):
                    channel = db.get_channel(int(alert["channel_id"]))
                    if channel and channel.get("enabled"):
                        channel_name = channel["name"]
                        delivered, delivery_status = await send_notification(
                            channel,
                            title,
                            msg,
                            payload={
                                "symbol": sym,
                                "asset_type": atype,
                                "condition": alert["condition"],
                                "threshold": alert["threshold"],
                                "observed": observed,
                                "price": quote.price,
                                "change_24h": quote.change_24h,
                                "rsi_14": quote.rsi_14,
                            },
                        )

                db.record_event(
                    alert_id=aid,
                    symbol=sym,
                    condition=alert["condition"],
                    threshold=float(alert["threshold"]),
                    observed_value=float(observed),
                    price=quote.price,
                    message=reason,
                    channel_name=channel_name,
                    delivered=delivered,
                    delivery_status=delivery_status,
                )
                db.update_alert_snapshot(
                    aid,
                    last_price=quote.price,
                    last_change_24h=quote.change_24h,
                    last_rsi=quote.rsi_14,
                    last_error="",
                    triggered=True,
                )
            else:
                db.update_alert_snapshot(
                    aid,
                    last_price=quote.price,
                    last_change_24h=quote.change_24h,
                    last_rsi=quote.rsi_14,
                    last_error="",
                    triggered=False,
                )

        summary = {
            "checked": checked,
            "triggered": triggered,
            "errors": errors,
            "ran_at": datetime.now(timezone.utc).isoformat(),
        }
        _last_cycle_at = summary["ran_at"]
        _last_cycle_summary = summary
        return summary


async def _background_loop() -> None:
    await asyncio.sleep(2)
    while True:
        try:
            summary = await run_check_cycle(force_quote=False)
            logger.info("Check cycle complete: %s", summary)
        except Exception as exc:
            logger.exception("Check cycle failed: %s", exc)
        await asyncio.sleep(settings.check_interval_seconds)


@asynccontextmanager
async def lifespan(_: FastAPI):
    global _scheduler_task
    db.init_db()
    logger.info("MarketPulse v%s initialized (db=%s, interval=%ss)", __version__, "postgres" if settings.is_postgres else "sqlite", settings.check_interval_seconds)
    _scheduler_task = asyncio.create_task(_background_loop())
    try:
        yield
    finally:
        if _scheduler_task:
            _scheduler_task.cancel()
            try:
                await _scheduler_task
            except asyncio.CancelledError:
                pass


app = FastAPI(title="MarketPulse", version=__version__, lifespan=lifespan)


def require_admin(x_api_key: str | None = Header(default=None)) -> None:
    if not settings.admin_api_key:
        return
    if x_api_key != settings.admin_api_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing X-API-Key header")


class AlertCreate(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=16)
    asset_type: Literal["stock", "crypto"] = "stock"
    condition: Literal["price_above", "price_below", "pct_change_24h", "rsi_above", "rsi_below"]
    threshold: float
    cooldown_minutes: int = Field(default=30, ge=0, le=10080)
    channel_id: int | None = None
    note: str = Field(default="", max_length=240)


class AlertToggle(BaseModel):
    enabled: bool


class ChannelCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    kind: Literal["discord", "slack", "telegram", "webhook"]
    target_url: str = Field(default="", max_length=500)
    telegram_bot_token: str = Field(default="", max_length=200)
    telegram_chat_id: str = Field(default="", max_length=100)


@app.get("/", include_in_schema=False)
async def dashboard() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
async def health() -> JSONResponse:
    stats = db.db_health()
    return JSONResponse(
        {
            "status": "ok",
            "version": __version__,
            "database": stats,
            "check_interval_seconds": settings.check_interval_seconds,
            "last_cycle_at": _last_cycle_at,
            "last_cycle_summary": _last_cycle_summary,
            "auth_required": bool(settings.admin_api_key),
        }
    )


@app.get("/api/meta")
async def api_meta() -> dict[str, Any]:
    return {
        "version": __version__,
        "db_engine": "postgres" if settings.is_postgres else "sqlite",
        "check_interval_seconds": settings.check_interval_seconds,
        "last_cycle_at": _last_cycle_at,
        "last_cycle_summary": _last_cycle_summary,
        "auth_required": bool(settings.admin_api_key),
    }


@app.get("/api/alerts")
async def api_list_alerts() -> list[dict[str, Any]]:
    return db.list_alerts()


@app.post("/api/alerts", status_code=201, dependencies=[Depends(require_admin)])
async def api_create_alert(body: AlertCreate) -> dict[str, Any]:
    if body.channel_id is not None and db.get_channel(body.channel_id) is None:
        raise HTTPException(status_code=400, detail="Notification channel not found")
    return db.create_alert(
        symbol=body.symbol.strip().upper(),
        asset_type=body.asset_type,
        condition=body.condition,
        threshold=body.threshold,
        cooldown_minutes=body.cooldown_minutes,
        channel_id=body.channel_id,
        note=body.note.strip(),
    )


@app.patch("/api/alerts/{alert_id}", dependencies=[Depends(require_admin)])
async def api_toggle_alert(alert_id: int, body: AlertToggle) -> dict[str, Any]:
    updated = db.update_alert_enabled(alert_id, body.enabled)
    if not updated:
        raise HTTPException(status_code=404, detail="Alert not found")
    return updated


@app.delete("/api/alerts/{alert_id}", dependencies=[Depends(require_admin)])
async def api_delete_alert(alert_id: int) -> dict[str, bool]:
    if not db.delete_alert(alert_id):
        raise HTTPException(status_code=404, detail="Alert not found")
    return {"deleted": True}


@app.get("/api/channels")
async def api_list_channels() -> list[dict[str, Any]]:
    return db.list_channels()


@app.post("/api/channels", status_code=201, dependencies=[Depends(require_admin)])
async def api_create_channel(body: ChannelCreate) -> dict[str, Any]:
    if body.kind == "telegram":
        if not body.telegram_bot_token.strip() or not body.telegram_chat_id.strip():
            raise HTTPException(status_code=400, detail="Telegram requires bot token and chat ID")
    else:
        if not body.target_url.strip().startswith(("https://", "http://")):
            raise HTTPException(status_code=400, detail="A valid http(s) webhook URL is required")
    return db.create_channel(
        name=body.name.strip(),
        kind=body.kind,
        target_url=body.target_url.strip(),
        telegram_bot_token=body.telegram_bot_token.strip(),
        telegram_chat_id=body.telegram_chat_id.strip(),
    )


@app.post("/api/channels/{channel_id}/test", dependencies=[Depends(require_admin)])
async def api_test_channel(channel_id: int) -> dict[str, Any]:
    ch = db.get_channel(channel_id)
    if not ch:
        raise HTTPException(status_code=404, detail="Channel not found")
    ok, info = await send_notification(
        ch,
        "MarketPulse Test Notification",
        "Your notification channel is connected and ready to deliver market alerts.",
        payload={"test": True},
    )
    return {"delivered": ok, "status": info}


@app.delete("/api/channels/{channel_id}", dependencies=[Depends(require_admin)])
async def api_delete_channel(channel_id: int) -> dict[str, bool]:
    if not db.delete_channel(channel_id):
        raise HTTPException(status_code=404, detail="Channel not found")
    return {"deleted": True}


@app.get("/api/events")
async def api_list_events(limit: int = 50) -> list[dict[str, Any]]:
    return db.list_events(limit=limit)


@app.get("/api/quote/{symbol}")
async def api_quote(symbol: str, asset_type: Literal["stock", "crypto"] = "stock") -> dict[str, Any]:
    try:
        q = await fetch_quote(symbol, asset_type, force=False)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {
        "symbol": q.symbol,
        "asset_type": q.asset_type,
        "price": q.price,
        "change_24h": q.change_24h,
        "rsi_14": q.rsi_14,
        "source": q.source,
    }


@app.post("/api/check-now", dependencies=[Depends(require_admin)])
async def api_check_now() -> dict[str, Any]:
    return await run_check_cycle(force_quote=True)
