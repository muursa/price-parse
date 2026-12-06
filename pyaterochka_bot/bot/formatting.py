"""Форматирование сообщений и клавиатур для Telegram (pyTelegramBotAPI)."""
from __future__ import annotations

from typing import List, Optional

from telebot import types

from pyaterochka_bot.models import Product


# ------------------------------------------------------------------ keyboards

def main_menu_kb() -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton("🔎 Поиск товаров", callback_data="menu:search"),
        types.InlineKeyboardButton("💸 Скидки", callback_data="menu:discounts"),
    )
    kb.add(
        types.InlineKeyboardButton("⭐ Избранное", callback_data="menu:favorites"),
        types.InlineKeyboardButton("🔔 Мои подписки", callback_data="menu:watches"),
    )
    kb.add(types.InlineKeyboardButton("ℹ️ Помощь", callback_data="menu:help"))
    return kb


def back_to_menu_kb() -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup()
    kb.add(types.InlineKeyboardButton("⬅️ В меню", callback_data="menu:main"))
    return kb


def products_list_kb(products: List[Product], prefix: str = "open") -> types.InlineKeyboardMarkup:
    """Список товаров кнопками (для выбора после поиска)."""
    kb = types.InlineKeyboardMarkup(row_width=1)
    for p in products[:10]:
        disc = f"  🔻{p.discount_percent}%" if p.discount_percent else ""
        title = _short(p.name, 40)
        kb.add(types.InlineKeyboardButton(
            f"{title} · {p.price:.2f} ₽{disc}",
            callback_data=f"{prefix}:{p.uid}",
        ))
    kb.add(types.InlineKeyboardButton("⬅️ В меню", callback_data="menu:main"))
    return kb


def product_actions_kb(
    p: Product, is_fav: bool, is_watched: bool, back_cb: str = "menu:discounts",
) -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup(row_width=2)
    kb.add(
        types.InlineKeyboardButton(
            "⭐ В избранное" if not is_fav else "✅ В избранном",
            callback_data=f"fav:{p.uid}",
        ),
        types.InlineKeyboardButton(
            "🔔 Следить за ценой" if not is_watched else "🔕 Не следить",
            callback_data=f"watch:{p.uid}",
        ),
    )
    row2 = []
    if p.old_price:
        row2.append(types.InlineKeyboardButton(
            f"📉 История цены", callback_data=f"hist:{p.uid}"))
    if p.product_url:
        row2.append(types.InlineKeyboardButton("🌐 Открыть на сайте", url=p.product_url))
    if row2:
        kb.row(*row2)
    kb.add(types.InlineKeyboardButton("⬅️ Назад", callback_data=back_cb))
    return kb


def pagination_kb(page: int, pages: int, action: str) -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup()
    row = []
    if page > 0:
        row.append(types.InlineKeyboardButton("⬅️ Назад", callback_data=f"{action}:p{page - 1}"))
    row.append(types.InlineKeyboardButton(f"{page + 1}/{pages}", callback_data="noop"))
    if page < pages - 1:
        row.append(types.InlineKeyboardButton("Вперёд ➡️", callback_data=f"{action}:p{page + 1}"))
    kb.row(*row)
    kb.add(types.InlineKeyboardButton("⬅️ В меню", callback_data="menu:main"))
    return kb


# ---------------------------------------------------------------- formatting

def _short(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def fmt_price_block(p: Product) -> str:
    line = f"<b>{p.price:,.2f} ₽</b> / {_unit(p)}".replace(",", " ")
    if p.old_price and p.old_price > p.price:
        pct = p.discount_percent
        old = f"{p.old_price:,.2f}".replace(",", " ")
        line += f"\n~~{old} ₽~~  🔥 <b>скидка {pct}%</b> (−{p.savings:,.2f} ₽)".replace(",", " ")
    return line


def _unit(p: Product) -> str:
    return p.unit or "шт"


def product_card_html(p: Product, is_fav: bool = False, is_watched: bool = False) -> str:
    badges = []
    if is_fav:
        badges.append("⭐")
    if is_watched:
        badges.append("🔔")
    head = " ".join(badges) + (" " if badges else "")
    cat = f"\n<i>{p.category}</i>" if p.category else ""
    return (
        f"{head}<b>{p.name}</b>{cat}\n\n"
        f"{fmt_price_block(p)}\n"
        f"<i>за 1 {_unit(p)}</i>"
    )


def product_line_html(p: Product, num: Optional[int] = None) -> str:
    n = f"{num}. " if num else "• "
    disc = ""
    if p.discount_percent:
        disc = f"  🔻 <b>-{p.discount_percent}%</b>"
    price = f"{p.price:,.2f} ₽".replace(",", " ")
    return f"{n}<b>{_short(p.name, 52)}</b>\n   {price}{disc}"


def search_results_header(query: str, count: int, demo: bool) -> str:
    src = "\n<i>(демо-данные: сайт временно недоступен из этой сети)</i>" if demo else ""
    return f"🔎 По запросу «<b>{query}</b>» найдено товаров: {count}{src}\nВыберите товар:"


def discounts_header(total: int, demo: bool) -> str:
    src = "\n<i>(демо-данные: сайт временно недоступен из этой сети)</i>" if demo else ""
    return f"💸 <b>Скидки «Пятёрочки»</b> — всего акционных товаров: {total}{src}"


def favorites_header(count: int) -> str:
    return f"⭐ <b>Избранное</b> — {count} шт.\nЦена обновляется автоматически при каждом просмотре."


def watches_header(count: int) -> str:
    return (
        f"🔔 <b>Подписки на изменение цены</b> — {count} шт.\n"
        f"Бот проверяет цены каждый час и присылает уведомление при любом изменении."
    )


def watch_added_html(p: Product) -> str:
    return (
        f"🔔 Подписка оформлена!\n\n<b>{p.name}</b>\n"
        f"Текущая цена: <b>{p.price:,.2f} ₽</b>\n\n"
        f"Я напишу вам, как только цена изменится ⬇️⬆️"
    ).replace(",", " ")


def price_change_html(p_old_name: str, old: float, new: float, unit: str) -> str:
    diff = new - old
    pct = abs(diff) / old * 100 if old else 0
    arrow = "📉 ПОДЕШАЛО" if diff < 0 else "📈 ПОДОРОЖАЛО"
    color = "🟢" if diff < 0 else "🔴"
    return (
        f"{color} <b>ЦЕНА ИЗМЕНИЛАСЬ — {arrow} на {pct:.1f}%</b>\n\n"
        f"<b>{p_old_name}</b>\n"
        f"Было: <s>{old:,.2f} ₽</s> → Стало: <b>{new:,.2f} ₽</b> / {unit}"
    ).replace(",", " ")


HELP_TEXT = (
    "🛒 <b>Бот цен «Пятёрочки»</b> — парсер цен и скидок pyaterochka.ru\n\n"
    "<b>Что умеет:</b>\n"
    "🔎 <b>Поиск</b> — напишите боту название товара текстом (например, «молоко») "
    "или нажмите «Поиск товаров» и отправьте запрос. Можно так же прислать ссылку "
    "на товар с сайта — бот распознает её.\n\n"
    "💸 <b>Скидки</b> — лучшие предложения дня картинкой + полный список акций "
    "с пагинацией по категориям.\n\n"
    "⭐ <b>Избранное</b> — сохраняйте товары, чтобы быстро сравнивать цены.\n\n"
    "🔔 <b>Уведомления о цене</b> — подпишитесь на любой товар: бот раз в час "
    "проверяет цену и пришлёт сообщение, когда она упадёт или вырастет.\n\n"
    "<b>Команды:</b>\n"
    "/start — главное меню\n"
    "/find &lt;запрос&gt; — быстрый поиск\n"
    "/sale — скидки\n"
    "/fav — избранное\n"
    "/watches — мои подписки\n"
    "/help — эта справка\n"
)
