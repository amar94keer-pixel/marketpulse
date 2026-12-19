from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from app.config import settings

if settings.is_postgres:
    import psycopg
    from psycopg.rows import dict_row


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _p() -> str:
    return "%s" if settings.is_postgres else "?"


@contextmanager
def get_conn() -> Iterator[Any]:
    if settings.is_postgres:
        conn = psycopg.connect(settings.database_url, row_factory=dict_row, autocommit=False)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    else:
        conn = sqlite3.connect(settings.sqlite_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def _rows_to_dicts(rows: list[Any]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def _row_to_dict(row: Any) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def init_db() -> None:
    id_col = "SERIAL PRIMARY KEY" if settings.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
    bool_type = "BOOLEAN" if settings.is_postgres else "INTEGER"
    bool_true = "TRUE" if settings.is_postgres else "1"
    bool_false = "FALSE" if settings.is_postgres else "0"

    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            f"""
            CREATE TABLE IF NOT EXISTS channels (
                id {id_col},
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                target_url TEXT NOT NULL DEFAULT '',
                telegram_bot_token TEXT NOT NULL DEFAULT '',
                telegram_chat_id TEXT NOT NULL DEFAULT '',
                enabled {bool_type} NOT NULL DEFAULT {bool_true},
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            f"""
            CREATE TABLE IF NOT EXISTS alerts (
                id {id_col},
                symbol TEXT NOT NULL,
                asset_type TEXT NOT NULL DEFAULT 'stock',
                condition TEXT NOT NULL,
                threshold DOUBLE PRECISION NOT NULL,
                cooldown_minutes INTEGER NOT NULL DEFAULT 30,
                channel_id INTEGER REFERENCES channels(id) ON DELETE SET NULL,
                note TEXT NOT NULL DEFAULT '',
                enabled {bool_type} NOT NULL DEFAULT {bool_true},
                last_price DOUBLE PRECISION,
                last_change_24h DOUBLE PRECISION,
                last_rsi DOUBLE PRECISION,
                last_checked_at TEXT,
                last_triggered_at TEXT,
                last_error TEXT NOT NULL DEFAULT '',
                trigger_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            f"""
            CREATE TABLE IF NOT EXISTS alert_events (
                id {id_col},
                alert_id INTEGER REFERENCES alerts(id) ON DELETE CASCADE,
                symbol TEXT NOT NULL,
                condition TEXT NOT NULL,
                threshold DOUBLE PRECISION NOT NULL,
                observed_value DOUBLE PRECISION NOT NULL,
                price DOUBLE PRECISION,
                message TEXT NOT NULL,
                channel_name TEXT NOT NULL DEFAULT '',
                delivered {bool_type} NOT NULL DEFAULT {bool_false},
                delivery_status TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )

        # Optional seed rows for immediate first-boot experience
        if settings.seed_defaults:
            cur.execute("SELECT COUNT(*) AS cnt FROM alerts")
            row = _row_to_dict(cur.fetchone())
            if row and int(row["cnt"]) == 0:
                now = utcnow_iso()
                default_ch_id = None
                if settings.default_webhook_url:
                    kind = "discord" if "discord.com/api/webhooks" in settings.default_webhook_url else (
                        "slack" if "hooks.slack.com" in settings.default_webhook_url else "webhook"
                    )
                    cur.execute(
                        f"INSERT INTO channels (name, kind, target_url, enabled, created_at) "
                        f"VALUES ({_p()}, {_p()}, {_p()}, {_p()}, {_p()}) RETURNING id"
                        if settings.is_postgres
                        else f"INSERT INTO channels (name, kind, target_url, enabled, created_at) "
                        f"VALUES ({_p()}, {_p()}, {_p()}, {_p()}, {_p()})",
                        ("Default Webhook", kind, settings.default_webhook_url, True if settings.is_postgres else 1, now),
                    )
                    if settings.is_postgres:
                        default_ch_id = cur.fetchone()["id"]
                    else:
                        default_ch_id = cur.lastrowid

                samples = [
                    ("BTC", "crypto", "price_above", 100000.0, 60, default_ch_id, "Bitcoin 6-figure breakout watch"),
                    ("ETH", "crypto", "pct_change_24h", 5.0, 60, default_ch_id, "Ethereum 24h momentum move"),
                    ("AAPL", "stock", "price_below", 200.0, 60, default_ch_id, "Apple pullback alert"),
                    ("NVDA", "stock", "rsi_above", 70.0, 120, default_ch_id, "NVIDIA overbought RSI watch"),
                ]
                for sym, atype, cond, thresh, cd, ch_id, note in samples:
                    cur.execute(
                        f"INSERT INTO alerts (symbol, asset_type, condition, threshold, cooldown_minutes, channel_id, note, enabled, created_at) "
                        f"VALUES ({_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()})",
                        (sym, atype, cond, thresh, cd, ch_id, note, True if settings.is_postgres else 1, now),
                    )


def _normalize_bool(item: dict[str, Any], key: str) -> dict[str, Any]:
    if key in item:
        item[key] = bool(item[key])
    return item


# --- Channels ---

def list_channels() -> list[dict[str, Any]]:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, name, kind, target_url, telegram_chat_id, enabled, created_at, "
                    "CASE WHEN telegram_bot_token <> '' THEN 1 ELSE 0 END AS has_bot_token "
                    "FROM channels ORDER BY id DESC")
        rows = _rows_to_dicts(cur.fetchall())
        for r in rows:
            _normalize_bool(r, "enabled")
            r["has_bot_token"] = bool(r.get("has_bot_token"))
        return rows


def get_channel(channel_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM channels WHERE id = {_p()}", (channel_id,))
        row = _row_to_dict(cur.fetchone())
        if row:
            _normalize_bool(row, "enabled")
        return row


def create_channel(
    name: str,
    kind: str,
    target_url: str = "",
    telegram_bot_token: str = "",
    telegram_chat_id: str = "",
) -> dict[str, Any]:
    now = utcnow_iso()
    enabled_val: Any = True if settings.is_postgres else 1
    with get_conn() as conn:
        cur = conn.cursor()
        if settings.is_postgres:
            cur.execute(
                f"INSERT INTO channels (name, kind, target_url, telegram_bot_token, telegram_chat_id, enabled, created_at) "
                f"VALUES ({_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}) RETURNING id",
                (name, kind, target_url, telegram_bot_token, telegram_chat_id, enabled_val, now),
            )
            cid = cur.fetchone()["id"]
        else:
            cur.execute(
                f"INSERT INTO channels (name, kind, target_url, telegram_bot_token, telegram_chat_id, enabled, created_at) "
                f"VALUES ({_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()})",
                (name, kind, target_url, telegram_bot_token, telegram_chat_id, enabled_val, now),
            )
            cid = cur.lastrowid
    ch = get_channel(int(cid))
    assert ch is not None
    ch["has_bot_token"] = bool(ch.pop("telegram_bot_token", ""))
    return ch


def delete_channel(channel_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(f"DELETE FROM channels WHERE id = {_p()}", (channel_id,))
        return cur.rowcount > 0


# --- Alerts ---

def list_alerts() -> list[dict[str, Any]]:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT a.*, c.name AS channel_name, c.kind AS channel_kind
            FROM alerts a
            LEFT JOIN channels c ON a.channel_id = c.id
            ORDER BY a.id DESC
            """
        )
        rows = _rows_to_dicts(cur.fetchall())
        for r in rows:
            _normalize_bool(r, "enabled")
        return rows


def get_alert(alert_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT a.*, c.name AS channel_name, c.kind AS channel_kind
            FROM alerts a
            LEFT JOIN channels c ON a.channel_id = c.id
            WHERE a.id = {_p()}
            """,
            (alert_id,),
        )
        row = _row_to_dict(cur.fetchone())
        if row:
            _normalize_bool(row, "enabled")
        return row


def create_alert(
    symbol: str,
    asset_type: str,
    condition: str,
    threshold: float,
    cooldown_minutes: int,
    channel_id: int | None,
    note: str = "",
) -> dict[str, Any]:
    now = utcnow_iso()
    enabled_val: Any = True if settings.is_postgres else 1
    with get_conn() as conn:
        cur = conn.cursor()
        if settings.is_postgres:
            cur.execute(
                f"INSERT INTO alerts (symbol, asset_type, condition, threshold, cooldown_minutes, channel_id, note, enabled, created_at) "
                f"VALUES ({_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}) RETURNING id",
                (symbol.upper(), asset_type, condition, threshold, cooldown_minutes, channel_id, note, enabled_val, now),
            )
            aid = cur.fetchone()["id"]
        else:
            cur.execute(
                f"INSERT INTO alerts (symbol, asset_type, condition, threshold, cooldown_minutes, channel_id, note, enabled, created_at) "
                f"VALUES ({_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()})",
                (symbol.upper(), asset_type, condition, threshold, cooldown_minutes, channel_id, note, enabled_val, now),
            )
            aid = cur.lastrowid
    row = get_alert(int(aid))
    assert row is not None
    return row


def update_alert_enabled(alert_id: int, enabled: bool) -> dict[str, Any] | None:
    val: Any = enabled if settings.is_postgres else (1 if enabled else 0)
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(f"UPDATE alerts SET enabled = {_p()} WHERE id = {_p()}", (val, alert_id))
        if cur.rowcount == 0:
            return None
    return get_alert(alert_id)


def update_alert_snapshot(
    alert_id: int,
    *,
    last_price: float | None = None,
    last_change_24h: float | None = None,
    last_rsi: float | None = None,
    last_error: str = "",
    triggered: bool = False,
) -> None:
    now = utcnow_iso()
    with get_conn() as conn:
        cur = conn.cursor()
        if triggered:
            cur.execute(
                f"""
                UPDATE alerts
                SET last_price = {_p()}, last_change_24h = {_p()}, last_rsi = {_p()},
                    last_checked_at = {_p()}, last_triggered_at = {_p()},
                    last_error = {_p()}, trigger_count = trigger_count + 1
                WHERE id = {_p()}
                """,
                (last_price, last_change_24h, last_rsi, now, now, last_error, alert_id),
            )
        else:
            cur.execute(
                f"""
                UPDATE alerts
                SET last_price = {_p()}, last_change_24h = {_p()}, last_rsi = {_p()},
                    last_checked_at = {_p()}, last_error = {_p()}
                WHERE id = {_p()}
                """,
                (last_price, last_change_24h, last_rsi, now, last_error, alert_id),
            )


def delete_alert(alert_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(f"DELETE FROM alerts WHERE id = {_p()}", (alert_id,))
        return cur.rowcount > 0


# --- Events ---

def record_event(
    alert_id: int,
    symbol: str,
    condition: str,
    threshold: float,
    observed_value: float,
    price: float | None,
    message: str,
    channel_name: str,
    delivered: bool,
    delivery_status: str,
) -> None:
    now = utcnow_iso()
    deliv_val: Any = delivered if settings.is_postgres else (1 if delivered else 0)
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            f"""
            INSERT INTO alert_events
                (alert_id, symbol, condition, threshold, observed_value, price, message, channel_name, delivered, delivery_status, created_at)
            VALUES ({_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()}, {_p()})
            """,
            (alert_id, symbol, condition, threshold, observed_value, price, message, channel_name, deliv_val, delivery_status, now),
        )


def list_events(limit: int = 50) -> list[dict[str, Any]]:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM alert_events ORDER BY id DESC LIMIT {_p()}", (max(1, min(limit, 200)),))
        rows = _rows_to_dicts(cur.fetchall())
        for r in rows:
            _normalize_bool(r, "delivered")
        return rows


def db_health() -> dict[str, Any]:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) AS cnt FROM alerts")
        alerts_count = int(_row_to_dict(cur.fetchone())["cnt"])
        cur.execute("SELECT COUNT(*) AS cnt FROM channels")
        channels_count = int(_row_to_dict(cur.fetchone())["cnt"])
        cur.execute("SELECT COUNT(*) AS cnt FROM alert_events")
        events_count = int(_row_to_dict(cur.fetchone())["cnt"])
    return {
        "engine": "postgres" if settings.is_postgres else "sqlite",
        "alerts": alerts_count,
        "channels": channels_count,
        "events": events_count,
    }


def _unused_json_helper(v: Any) -> str:
    return json.dumps(v)
