"""Хранилище: SQLite (избранное, подписки на цены, история цен, кэш товаров)."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import List, Optional

from pyaterochka_bot.config import DB_PATH
from pyaterochka_bot.models import Product, Watch, PriceHistoryPoint

_SCHEMA = """
CREATE TABLE IF NOT EXISTS favorites (
    chat_id INTEGER NOT NULL,
    uid     TEXT    NOT NULL,
    added_at INTEGER NOT NULL,
    PRIMARY KEY (chat_id, uid)
);

CREATE TABLE IF NOT EXISTS watches (
    chat_id INTEGER NOT NULL,
    uid     TEXT    NOT NULL,
    last_price REAL NOT NULL,
    created_at INTEGER NOT NULL,
    threshold_percent REAL NOT NULL DEFAULT 0,
    notify_on_increase INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (chat_id, uid)
);

CREATE TABLE IF NOT EXISTS price_history (
    uid     TEXT    NOT NULL,
    ts      INTEGER NOT NULL,
    price   REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_history_uid ON price_history(uid, ts);

CREATE TABLE IF NOT EXISTS products (
    uid     TEXT PRIMARY KEY,
    data    TEXT NOT NULL,
    updated_at INTEGER NOT NULL
);
"""


class Database:
    """Тонкая потокобезопасная обёртка над SQLite."""

    def __init__(self, path: str | None = None):
        path = str(path or DB_PATH)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    # --- Избранное ----------------------------------------------------------

    def add_favorite(self, chat_id: int, uid: str) -> bool:
        """True, если товар добавлен; False — если уже был."""
        with self._lock:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO favorites(chat_id, uid, added_at) VALUES (?,?,?)",
                (chat_id, uid, int(time.time())),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def remove_favorite(self, chat_id: int, uid: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM favorites WHERE chat_id=? AND uid=?", (chat_id, uid)
            )
            self._conn.commit()
            return cur.rowcount > 0

    def is_favorite(self, chat_id: int, uid: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM favorites WHERE chat_id=? AND uid=?", (chat_id, uid)
            ).fetchone()
            return row is not None

    def list_favorites(self, chat_id: int) -> List[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT uid FROM favorites WHERE chat_id=? ORDER BY added_at DESC",
                (chat_id,),
            ).fetchall()
            return [r["uid"] for r in rows]

    # --- Подписки на цену -----------------------------------------------------

    def add_watch(self, watch: Watch) -> bool:
        with self._lock:
            cur = self._conn.execute(
                """INSERT OR IGNORE INTO watches
                   (chat_id, uid, last_price, created_at, threshold_percent, notify_on_increase)
                   VALUES (?,?,?,?,?,?)""",
                (
                    watch.chat_id, watch.product_uid, watch.last_price,
                    watch.created_at, watch.threshold_percent,
                    int(watch.notify_on_increase),
                ),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def remove_watch(self, chat_id: int, uid: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM watches WHERE chat_id=? AND uid=?", (chat_id, uid)
            )
            self._conn.commit()
            return cur.rowcount > 0

    def is_watched(self, chat_id: int, uid: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM watches WHERE chat_id=? AND uid=?", (chat_id, uid)
            ).fetchone()
            return row is not None

    def list_watches(self, chat_id: Optional[int] = None) -> List[Watch]:
        q = "SELECT * FROM watches"
        args: tuple = ()
        if chat_id is not None:
            q += " WHERE chat_id=?"
            args = (chat_id,)
        q += " ORDER BY created_at DESC"
        with self._lock:
            rows = self._conn.execute(q, args).fetchall()
        return [
            Watch(
                chat_id=r["chat_id"],
                product_uid=r["uid"],
                last_price=r["last_price"],
                created_at=r["created_at"],
                threshold_percent=r["threshold_percent"],
                notify_on_increase=bool(r["notify_on_increase"]),
            )
            for r in rows
        ]

    def update_watch_price(self, chat_id: int, uid: str, new_price: float) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE watches SET last_price=? WHERE chat_id=? AND uid=?",
                (new_price, chat_id, uid),
            )
            self._conn.commit()

    # --- История цен ----------------------------------------------------------

    def add_history_point(self, uid: str, price: float) -> None:
        now = int(time.time())
        with self._lock:
            last = self._conn.execute(
                "SELECT ts, price FROM price_history WHERE uid=? ORDER BY ts DESC LIMIT 1",
                (uid,),
            ).fetchone()
            # не дублируем точку с той же ценой в пределах минуты
            if last is not None and abs(last["price"] - price) < 0.01 \
                    and now - last["ts"] < 60:
                return
            if last is not None and now <= last["ts"]:
                now = last["ts"] + 1  # гарантируем строгую хронологичность точек
            self._conn.execute(
                "INSERT INTO price_history(uid, ts, price) VALUES (?,?,?)",
                (uid, now, price),
            )
            self._conn.commit()

    def get_history(self, uid: str, limit: int = 50) -> List[PriceHistoryPoint]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT ts, price FROM price_history WHERE uid=? ORDER BY ts DESC LIMIT ?",
                (uid, limit),
            ).fetchall()
        return [PriceHistoryPoint(ts=r["ts"], price=r["price"]) for r in reversed(rows)]

    def min_max_price(self, uid: str) -> Optional[tuple[float, float]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT MIN(price) mn, MAX(price) mx FROM price_history WHERE uid=?",
                (uid,),
            ).fetchone()
        if row and row["mn"] is not None:
            return float(row["mn"]), float(row["mx"])
        return None

    # --- Кэш товаров ------------------------------------------------------------

    def save_product(self, p: Product) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO products(uid, data, updated_at) VALUES (?,?,?)",
                (p.uid, json.dumps(p.to_dict(), ensure_ascii=False), int(time.time())),
            )
            self._conn.commit()

    def save_products(self, products: List[Product]) -> None:
        now = int(time.time())
        with self._lock:
            self._conn.executemany(
                "INSERT OR REPLACE INTO products(uid, data, updated_at) VALUES (?,?,?)",
                [(p.uid, json.dumps(p.to_dict(), ensure_ascii=False), now) for p in products],
            )
            self._conn.commit()

    def get_product(self, uid: str) -> Optional[Product]:
        with self._lock:
            row = self._conn.execute(
                "SELECT data FROM products WHERE uid=?", (uid,)
            ).fetchone()
        return Product.from_dict(json.loads(row["data"])) if row else None

    def all_products(self) -> List[Product]:
        with self._lock:
            rows = self._conn.execute("SELECT data FROM products").fetchall()
        return [Product.from_dict(json.loads(r["data"])) for r in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
