#!/usr/bin/env python3
"""Точка входа Telegram-бота цен «Пятёрочки».

Запуск:
    export TELEGRAM_BOT_TOKEN="123:ABC..."
    python run.py [--once-check]  # --once-check — разово проверить цены и выйти
"""
from __future__ import annotations

import argparse
import logging
import signal
import sys
import time

from apscheduler.schedulers.background import BackgroundScheduler

from pyaterochka_bot import config
from pyaterochka_bot.bot.main import BotApp

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)
log = logging.getLogger("p5bot")


def main() -> int:
    ap = argparse.ArgumentParser(description="Pyaterochka price bot")
    ap.add_argument("--token", default=None, help="Telegram bot token")
    ap.add_argument("--once-check", action="store_true",
                    help="Один раз обновить цены подписок, разослать уведомления и выйти")
    args = ap.parse_args()

    token = args.token or config.BOT_TOKEN
    if not token and not args.once_check:
        log.error("Не задан токен. Экспортируйте TELEGRAM_BOT_TOKEN или передайте --token")
        return 2

    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    app = BotApp(token or "DUMMY")

    if args.once_check:
        n = app.check_prices()
        log.info("Проверка завершена, уведомлений отправлено: %d", n)
        return 0

    # Планировщик: проверка цен подписок + прогрев кэша скидок
    sched = BackgroundScheduler(timezone="Europe/Moscow")
    sched.add_job(
        lambda: _safe(app.check_prices),
        "interval",
        minutes=config.CHECK_INTERVAL_MINUTES,
        id="price_check",
        max_instances=1,
        coalesce=True,
    )
    sched.add_job(
        lambda: _safe(lambda: app.live_discounts(force=True)),
        "interval",
        hours=config.REFRESH_DISCOUNTS_HOURS,
        id="refresh_discounts",
        max_instances=1,
        coalesce=True,
    )
    sched.start()
    log.info("Бот запущен. Интервал проверки цен: %d мин.", config.CHECK_INTERVAL_MINUTES)

    stop = {"flag": False}

    def _sig(*_):
        stop["flag"] = True
        log.info("Остановка бота…")
        sched.shutdown(wait=False)

    signal.signal(signal.SIGINT, _sig)
    signal.signal(signal.SIGTERM, _sig)

    while not stop["flag"]:
        try:
            app.poll(timeout=25)
        except KeyboardInterrupt:
            break
        except Exception as e:
            log.warning("polling error: %s — переподключение через 5с", e)
            time.sleep(5)
    return 0


def _safe(fn) -> None:
    try:
        fn()
    except Exception:
        log.exception("scheduled job failed")


if __name__ == "__main__":
    sys.exit(main())
