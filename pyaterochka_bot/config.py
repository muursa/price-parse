"""Конфигурация бота."""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("P5_BOT_DATA_DIR", BASE_DIR / "data"))
ASSETS_DIR = BASE_DIR / "assets"

# Токен Telegram-бота (получить у @BotFather)
BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")

# --- Парсер 5очка.ру -------------------------------------------------------
# Реальный источник цен — интернет-витрина «Пятёрочки».
PYATEROCHEKKA_BASE_URL = os.getenv("P5_BASE_URL", "https://pyaterochka.ru")
SEARCH_PATH = "/search/"          # ?text=<запрос>
DISCOUNTS_PATH = "/sale/"         # страница всех акций
CATALOG_PATH = "/catalog/"

HTTP_TIMEOUT = int(os.getenv("P5_HTTP_TIMEOUT", "15"))
HTTP_RETRIES = int(os.getenv("P5_HTTP_RETRIES", "3"))
REQUEST_DELAY = float(os.getenv("P5_REQUEST_DELAY", "0.7"))  # вежливость к серверу

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:127.0) Gecko/20100101 Firefox/127.0",
]

# Если сайт недоступен/заблокирован — бот может работать на демо-данных
# (детерминированный каталог, цены слегка «дрейфуют» между прогонами).
USE_DEMO_FALLBACK: bool = os.getenv("P5_DEMO", "auto").lower() in ("1", "true", "auto")

# --- Периодические задачи ---------------------------------------------------
CHECK_INTERVAL_MINUTES = int(os.getenv("P5_CHECK_INTERVAL", "60"))   # обход подписок на цены
REFRESH_DISCOUNTS_HOURS = int(os.getenv("P5_REFRESH_INTERVAL", "6"))  # обновление каталога скидок

# --- UI ---------------------------------------------------------------------
PAGE_SIZE = 5              # товаров в одной карточке-странице
TOP_DEALS_COUNT = 6        # лучших предложений на картинке
IMAGE_WIDTH = 1000

DB_PATH = DATA_DIR / "bot.db"
