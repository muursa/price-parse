"""Демо-данные для работы офлайн / при недоступности сайта.

Каталог детерминирован (seed по uid), но цены слегка «дрейфуют» между
проверками — так подписки на изменение цены можно протестировать сразу.
"""
from __future__ import annotations

import hashlib
import random
import time
from typing import List, Optional

from pyaterochka_bot.models import Product

# name, base_price, unit, category, has_discount
_DEMO_CATALOG: list[tuple[str, float, str, str, bool]] = [
    ("Молоко «Простоквашино» 2.5%, 930 мл", 89.99, "шт", "Молочное и молочные продукты", True),
    ("Хлеб белый «Наше» нарезной, 400 г", 34.99, "шт", "Хлеб и выпечка", False),
    ("Бананы свежие, 1 кг", 59.90, "кг", "Фрукты и овощи", True),
    ("Яблоки Гренни Смит, 1 кг", 99.99, "кг", "Фрукты и овощи", False),
    ("Куриное филе охлаждённое «Петелинка», ~600 г", 219.90, "кг", "Мясо и птица", True),
    ("Свинина шейная, 1 кг", 429.99, "кг", "Мясо и птица", False),
    ("Сахар-песок «Русский», 1 кг", 74.99, "шт", "Бакалея", False),
    ("Макароны «Макфа» перья, 400 г", 56.90, "шт", "Бакалея", True),
    ("Масло подсолнечное «Милана», 1 л", 129.99, "шт", "Масла и соусы", False),
    ("Кетчуп «Heinz» томатный, 350 г", 149.90, "шт", "Масла и соусы", True),
    ("Кофе молотый «Jacobs Monarch», 190 г", 379.99, "шт", "Чай и кофе", True),
    ("Чай зелёный «Greenfield», 100 пак.", 219.90, "шт", "Чай и кофе", False),
    ("Яйцо куриное С1, 10 шт", 94.99, "шт", "Молочное и молочные продукты", False),
    ("Сыр российский 50%, 200 г", 159.90, "шт", "Молочное и молочные продукты", True),
    ("Творог «Простоквашино» 5%, 200 г", 84.99, "шт", "Молочное и молочные продукты", False),
    ("Рис круглозёрный «Краснодарка», 900 г", 89.90, "шт", "Бакалея", False),
    ("Гречка ядричная, 800 г", 79.99, "шт", "Бакалея", True),
    ("Картофель мытый, 1 кг", 39.90, "кг", "Фрукты и овощи", False),
    ("Огурцы гладкие, 1 кг", 149.99, "кг", "Фрукты и овощи", True),
    ("Помидоры черри, 250 г", 129.90, "шт", "Фрукты и овощи", False),
    ("Филе минтая замороженное, 500 г", 189.99, "шт", "Рыба и морепродукты", True),
    ("Сёмга слабосолёная нарезка, 100 г", 259.90, "шт", "Рыба и морепродукты", False),
    ("Шоколад «Алёнка» молочный, 90 г", 74.99, "шт", "Сладости", False),
    ("Печенье «Юбилейное» овсяное, 240 г", 64.90, "шт", "Сладости", True),
    ("Зерновые хлопья «Нестле» шоколадные, 375 г", 199.99, "шт", "Сладости", False),
    ("Вода «Святой источник» негаз., 1.5 л", 44.90, "шт", "Напитки", False),
    ("Сок «Добрый» яблочный, 1 л", 99.99, "шт", "Напитки", True),
    ("Кола Coca-Cola, 1.5 л", 119.90, "шт", "Напитки", False),
    ("Колбаса «Докторская» ГОСТ, 400 г", 219.99, "шт", "Колбасы и деликатесы", True),
    ("Сосиски молочные «Микоян», 480 г", 169.90, "шт", "Колбасы и деликатесы", False),
    ("Пицца «Pepperoni» замороженная, 330 г", 249.99, "шт", "Замороженные продукты", True),
    ("Пельмени «Сибирская коллекция», 900 г", 329.90, "шт", "Замороженные продукты", False),
    ("Мыло хозяйственное, 200 г", 39.99, "шт", "Бытовая химия", False),
    ("Средство для посуды «Fairy», 500 мл", 159.90, "шт", "Бытовая химия", True),
    ("Стикеры для заметок, блок", 89.99, "шт", "Товары для дома", False),
    ("Корм для кошек «Whiskas», 450 г", 149.90, "шт", "Товары для животных", True),
]


def _uid(name: str) -> str:
    return hashlib.md5(name.encode("utf-8")).hexdigest()[:12]


def _price_drift(uid: str, base: float) -> float:
    """Небольшой детерминированный дрейф цены вокруг базовой.

    Зависит от uid и текущего часового интервала, поэтому при каждой
    новой проверке (раз в час) цена может чуть измениться — этого хватает,
    чтобы продемонстрировать работу подписок на уведомления.
    """
    bucket = int(time.time() // 3600)
    rng = random.Random(f"{uid}:{bucket}")
    factor = rng.uniform(0.93, 1.07)
    return round(base * factor, 2)


def build_demo_products(
    query: Optional[str] = None,
    only_discounts: bool = False,
    limit: int = 50,
) -> List[Product]:
    products: List[Product] = []
    for name, base, unit, category, discounted in _DEMO_CATALOG:
        if query and query.lower().strip() not in name.lower():
            # нестрогое совпадение: любые общие слова
            q_words = set(query.lower().split())
            n_words = set(name.lower())
            if not q_words & {w for w in name.lower().split()}:
                continue
        uid = _uid(name)
        price = _price_drift(uid, base)
        old_price: Optional[float] = None
        if discounted:
            old_price = round(price * random.Random(uid).uniform(1.15, 1.45), 2)
            if old_price <= price:
                old_price = round(price * 1.2, 2)
        if only_discounts and not discounted:
            continue
        products.append(
            Product(
                uid=uid,
                name=name,
                price=price,
                old_price=old_price,
                unit=unit,
                image_url="",
                product_url=f"https://pyaterochka.ru/catalog/{uid}/",
                category=category,
                is_discount=discounted,
                description="Демо-данные (сайт временно недоступен из этой сети).",
            )
        )
        if len(products) >= limit:
            break
    return products


def demo_find_by_uid(uid: str) -> Optional[Product]:
    for p in build_demo_products(limit=1000):
        if p.uid == uid:
            return p
    return None
