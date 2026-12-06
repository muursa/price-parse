"""Модели данных бота."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional


@dataclass
class Product:
    """Товар «Пятёрочки»."""

    uid: str                       # стабильный id (slug из URL или hash названия)
    name: str                      # название товара
    price: float                   # текущая цена, руб.
    old_price: Optional[float] = None  # цена до скидки (если есть)
    unit: str = "шт"               # шт / кг / л
    image_url: str = ""            # ссылка на картинку товара
    product_url: str = ""          # страница товара в интернет-магазине
    category: str = ""             # категория
    is_discount: bool = False      # товар участвует в акции
    description: str = ""

    @property
    def discount_percent(self) -> Optional[int]:
        """Процент скидки, если известна старая цена."""
        if self.old_price and self.old_price > self.price > 0:
            return round((self.old_price - self.price) / self.old_price * 100)
        return None

    @property
    def savings(self) -> Optional[float]:
        """Сколько рублей можно сэкономить."""
        if self.old_price and self.old_price > self.price:
            return round(self.old_price - self.price, 2)
        return None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Product":
        allowed = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in allowed})


@dataclass
class PriceHistoryPoint:
    ts: int          # unix timestamp
    price: float


@dataclass
class Watch:
    """Подписка пользователя на изменение цены товара."""

    chat_id: int
    product_uid: str
    last_price: float
    created_at: int
    threshold_percent: float = 0.0   # уведомлять только при изменении >= N%
    notify_on_increase: bool = True  # слать и при повышении цены

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Watch":
        allowed = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in d.items() if k in allowed})
