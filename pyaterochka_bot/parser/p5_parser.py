"""Парсер цен интернет-витрины «Пятёрочка» (pyaterochka.ru).

Стратегия:
1. Пробуем JSON API, который использует фронтенд сайта.
2. Если API недоступен — HTML-парсинг страницы поиска/акций (BeautifulSoup + regex).
3. Если и HTML не отдаётся (бот запущен вне РФ / сайт блокирует) — прозрачный
   fallback на демо-каталог, чтобы интерфейс бота оставался полностью рабочим.

Все методы возвращают список Product; источник можно узнать через ``last_source``.
"""
from __future__ import annotations

import hashlib
import logging
import re
import time
from typing import List, Optional
from urllib.parse import quote_plus, urljoin

import requests

from pyaterochka_bot.config import (
    PYATEROCHEKKA_BASE_URL,
    SEARCH_PATH,
    DISCOUNTS_PATH,
    HTTP_TIMEOUT,
    HTTP_RETRIES,
    REQUEST_DELAY,
    USER_AGENTS,
    USE_DEMO_FALLBACK,
)
from pyaterochka_bot.models import Product
from pyaterochka_bot.parser.demo_data import build_demo_products, demo_find_by_uid

log = logging.getLogger(__name__)


def _norm_price(raw) -> Optional[float]:
    """'89 990' / '89.99 руб.' / 89.99 -> 89.99 (копейки разделяются точкой/пробелом)."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        v = float(raw)
        # на сайте цены иногда в копейках целым числом
        return round(v / 100, 2) if v > 100000 else round(v, 2)
    s = str(raw)
    m = re.search(r"(\d[\d\s\u00a0.,]*)", s)
    if not m:
        return None
    t = m.group(1).replace(" ", "").replace("\u00a0", "").replace(",", ".")
    try:
        return round(float(t), 2)
    except ValueError:
        return None


class PyaterochkaParser:
    SOURCE_LIVE = "live"
    SOURCE_DEMO = "demo"

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": USER_AGENTS[0],
                "Accept-Language": "ru-RU,ru;q=0.9",
                "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
            }
        )
        self.last_source: str = ""

    # ------------------------------------------------------------------ utils

    def _get(self, url: str, **kw) -> Optional[requests.Response]:
        for attempt in range(HTTP_RETRIES):
            try:
                resp = self.session.get(url, timeout=HTTP_TIMEOUT, **kw)
                if resp.status_code == 200:
                    time.sleep(REQUEST_DELAY)
                    return resp
                log.debug("GET %s -> %s", url, resp.status_code)
                if resp.status_code in (403, 429):
                    break
            except requests.RequestException as e:
                log.debug("GET %s error: %s", url, e)
                time.sleep(1 + attempt)
        return None

    @staticmethod
    def _uid_from_url(url: str, name: str) -> str:
        m = re.search(r"/(?:catalog|product)/([^/]+)", url or "")
        if m:
            return hashlib.md5(m.group(1).encode()).hexdigest()[:12]
        return hashlib.md5((name or url or time.time_ns().__str__()).encode()).hexdigest()[:12]

    # ------------------------------------------------------------- live parse

    def _try_api_search(self, query: str) -> List[Product]:
        """Попытка использовать внутренний JSON-API сайта."""
        candidates = [
            f"{PYATEROCHEKKA_BASE_URL}/api/search/?text={quote_plus(query)}",
            f"{PYATEROCHEKKA_BASE_URL}/api/v1/products/search?query={quote_plus(query)}",
        ]
        for url in candidates:
            resp = self._get(url)
            if not resp:
                continue
            try:
                data = resp.json()
            except ValueError:
                continue
            items = data.get("items") or data.get("products") or data.get("data") or []
            products = self._products_from_json(items)
            if products:
                return products
        return []

    def _products_from_json(self, items: list) -> List[Product]:
        out: List[Product] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            name = (
                it.get("name") or it.get("title") or it.get("productName") or ""
            ).strip()
            price = _norm_price(
                it.get("price") or it.get("currentPrice") or it.get("cost")
            )
            if not name or price is None:
                continue
            old = _norm_price(it.get("oldPrice") or it.get("basePrice") or it.get("priceOld"))
            url = it.get("url") or it.get("link") or ""
            img = it.get("imageUrl") or it.get("image") or it.get("imagePath") or ""
            uid = self._uid_from_url(url, name)
            out.append(
                Product(
                    uid=uid,
                    name=name,
                    price=price,
                    old_price=old if old and old > price else None,
                    unit=it.get("unit") or it.get("measure") or "шт",
                    image_url=urljoin(PYATEROCHEKKA_BASE_URL, img) if img else "",
                    product_url=urljoin(PYATEROCHEKKA_BASE_URL, url) if url else "",
                    category=(it.get("category") or {}).get("name", "")
                    if isinstance(it.get("category"), dict)
                    else str(it.get("category") or ""),
                    is_discount=bool(old and old > price) or bool(it.get("isDiscounted")),
                )
            )
        return out

    def _parse_html(self, html: str, base: str) -> List[Product]:
        """Универсальный разбор карточек товаров из HTML."""
        products: List[Product] = []
        try:
            from bs4 import BeautifulSoup
        except ImportError:
            return products
        soup = BeautifulSoup(html, "html.parser")

        # 1) данные могут лежать в <script type="application/json">
        for tag in soup.find_all("script"):
            text = tag.string or ""
            if '"price"' in text and ("itemListElement" in text or "product" in text.lower()):
                for m in re.finditer(r"\{[^{}]*\"price\"[^{}]*\}", text):
                    pass  # рекурсивный JSON лучше искать целиком ниже
                # попробуем целиком распарсить как ld+json
                try:
                    import json as _json

                    data = _json.loads(text)
                    prods = self._products_from_ldjson(data)
                    products.extend(prods)
                except Exception:
                    continue
        if products:
            return products

        # 2) классические карточки
        card_sel = (
            "[class*=product-card], [class*=ProductCard], [class*=goods-item], "
            "[class*=tile], li[class*=item]"
        )
        for card in soup.select(card_sel):
            a = card.find("a", href=True)
            name_el = card.find(["h3", "h4", "div", "span"], class_=re.compile("name|title", re.I))
            name = (name_el.get_text(strip=True) if name_el else "")
            if not name and a:
                name = a.get_text(strip=True)
            price_el = card.find(class_=re.compile("price", re.I))
            price = _norm_price(price_el.get_text() if price_el else None)
            if not name or price is None or len(name) < 3:
                continue
            old_el = card.find(class_=re.compile("(old|prev|cross).*price|price.*old", re.I))
            old = _norm_price(old_el.get_text()) if old_el else None
            img_el = card.find("img")
            img = ""
            if img_el:
                img = img_el.get("src") or img_el.get("data-src") or ""
            href = a["href"] if a else ""
            uid = self._uid_from_url(href, name)
            products.append(
                Product(
                    uid=uid,
                    name=name,
                    price=price,
                    old_price=old if old and old > price else None,
                    unit="шт",
                    image_url=urljoin(base, img) if img else "",
                    product_url=urljoin(base, href) if href else "",
                    is_discount=bool(old and old > price),
                )
            )
        return products

    def _products_from_ldjson(self, node) -> List[Product]:
        found: List[Product] = []
        if isinstance(node, dict):
            if node.get("@type") in ("Product", "Offer") and "offers" in node:
                name = str(node.get("name", "")).strip()
                offers = node["offers"]
                offers = offers[0] if isinstance(offers, list) and offers else offers
                if isinstance(offers, dict) and name:
                    price = _norm_price(offers.get("price") or offers.get("lowPrice"))
                    old = _norm_price(offers.get("priceOlder") or offers.get("originalPrice"))
                    if price is not None:
                        found.append(
                            Product(
                                uid=self._uid_from_url(node.get("url", ""), name),
                                name=name,
                                price=price,
                                old_price=old if old and old > price else None,
                                image_url=node.get("image", "")
                                if isinstance(node.get("image"), str)
                                else (node.get("image") or [""])[0]
                                if isinstance(node.get("image"), list)
                                else "",
                                product_url=node.get("url", ""),
                                is_discount=bool(old and old > price),
                            )
                        )
            for v in node.values():
                found.extend(self._products_from_ldjson(v))
        elif isinstance(node, list):
            for v in node:
                found.extend(self._products_from_ldjson(v))
        return found

    # ----------------------------------------------------------- public API

    def search(self, query: str, limit: int = 30) -> List[Product]:
        """Поиск товаров по названию."""
        products = self._try_api_search(query)
        source = self.SOURCE_LIVE
        if not products:
            url = f"{PYATEROCHEKKA_BASE_URL}{SEARCH_PATH}?text={quote_plus(query)}"
            resp = self._get(url)
            if resp is not None:
                products = self._parse_html(resp.text, PYATEROCHEKKA_BASE_URL)
                source = self.SOURCE_LIVE
        if not products and USE_DEMO_FALLBACK:
            products = build_demo_products(query=query, limit=limit)
            source = self.SOURCE_DEMO
        self.last_source = source
        return products[:limit]

    def discounts(self, limit: int = 60) -> List[Product]:
        """Товары со скидкой (страница акций)."""
        products: List[Product] = []
        url = f"{PYATEROCHEKKA_BASE_URL}{DISCOUNTS_PATH}"
        resp = self._get(url)
        if resp is not None:
            products = self._parse_html(resp.text, PYATEROCHEKKA_BASE_URL)
            products = [p for p in products if p.old_price and p.old_price > p.price]
        if not products:
            # ищем акционные товары через поиск по популярным категориям
            for q in ("молоко", "сыр", "мясо", "фрукты", "кофе"):
                products.extend(self._try_api_search(q))
            products = [p for p in products if p.is_discount]
        if not products and USE_DEMO_FALLBACK:
            products = build_demo_products(only_discounts=True, limit=limit)
            self.last_source = self.SOURCE_DEMO
            return products[:limit]
        self.last_source = self.SOURCE_LIVE if products else self.SOURCE_DEMO
        return products[:limit]

    def get_product(self, uid: str) -> Optional[Product]:
        """Товар по uid: сначала живой поиск по всем кэшированным словам невозможен,
        поэтому пробуем демо-каталог и общий список скидок."""
        demo = demo_find_by_uid(uid)
        if demo:
            self.last_source = self.SOURCE_DEMO
            return demo
        for p in self.discounts(limit=200):
            if p.uid == uid:
                return p
        return None

    def refresh_prices(self, uids_products: List[Product]) -> List[Product]:
        """Обновить цены известных товаров (для подписок).

        Ищем каждый товар по первым двум словам названия; при недоступности
        сайта пересчитываем демо-цену (она дрейфует во времени).
        """
        updated: List[Product] = []
        for p in uids_products:
            new_p: Optional[Product] = None
            if self.last_source != self.SOURCE_DEMO:
                words = re.findall(r"[а-яёa-z]{3,}", p.name.lower())
                query = " ".join(words[:2]) if words else p.name
                try:
                    results = self.search(query, limit=10)
                except Exception:
                    results = []
                for r in results:
                    if r.uid == p.uid or r.name.lower() == p.name.lower():
                        new_p = r
                        break
            if new_p is None and USE_DEMO_FALLBACK:
                demo = demo_find_by_uid(p.uid)
                if demo:
                    new_p = demo
            updated.append(new_p or p)
        return updated
