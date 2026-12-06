"""Основная логика Telegram-бота: меню, поиск, скидки, избранное, подписки."""
from __future__ import annotations

import io
import logging
import re
import time
from typing import Dict, List, Optional, Tuple

from telebot import TeleBot, types
from telebot.apihelper import ApiTelegramException

from pyaterochka_bot import config
from pyaterochka_bot.bot import formatting as F
from pyaterochka_bot.bot.images import render_top_deals_image
from pyaterochka_bot.models import Product, Watch
from pyaterochka_bot.parser.p5_parser import PyaterochkaParser
from pyaterochka_bot.storage.database import Database

log = logging.getLogger(__name__)

# uid -> (Product, timestamp): кэш последних показанных товаров
# (нужен, чтобы по callback 'open:<uid>' мгновенно показать карточку)
_product_cache: Dict[str, Product] = {}


def _cache_products(products: List[Product]) -> None:
    for p in products:
        _product_cache[p.uid] = p


def _kb_insert(kb: types.InlineKeyboardMarkup, index: int, button: types.InlineKeyboardButton) -> None:
    """Вставить кнопку-ряд в inline-клавиатуру на позицию index."""
    kb.keyboard.insert(index, [button])


class BotApp:
    def __init__(self, token: str, db: Optional[Database] = None):
        self.bot = TeleBot(token, parse_mode="HTML", threaded=True)
        self.db = db or Database()
        self.parser = PyaterochkaParser()
        # состояние поиска: chat_id -> True (ждём запрос)
        self._awaiting_search: set[int] = set()
        # кэш списка скидок: (products, ts)
        self._discounts_cache: Tuple[List[Product], float] = ([], 0.0)
        self._register_handlers()
        self._set_commands()

    # ------------------------------------------------------------- helpers

    def _set_commands(self) -> None:
        try:
            self.bot.set_my_commands([
                types.BotCommand("start", "Главное меню"),
                types.BotCommand("find", "Поиск товара по названию"),
                types.BotCommand("sale", "Скидки и акции"),
                types.BotCommand("fav", "Избранное"),
                types.BotCommand("watches", "Мои подписки на цены"),
                types.BotCommand("help", "Помощь"),
            ])
        except Exception as e:  # сеть может быть недоступна при старте
            log.warning("set_my_commands failed: %s", e)

    def get_product(self, uid: str) -> Optional[Product]:
        """Товар из памяти → БД → парсера (демо/лайв)."""
        p = _product_cache.get(uid) or self.db.get_product(uid)
        if p:
            # всегда подтягиваем актуальную цену, если можем
            fresh = None
            try:
                fresh = self.parser.get_product(uid)
            except Exception:
                fresh = None
            if fresh:
                p.price, p.old_price = fresh.price, fresh.old_price
                p.is_discount = fresh.is_discount
            return p
        try:
            p = self.parser.get_product(uid)
        except Exception:
            p = None
        if p:
            _product_cache[uid] = p
            self.db.save_product(p)
        return p

    def live_discounts(self, force: bool = False) -> List[Product]:
        products, ts = self._discounts_cache
        if not force and products and time.time() - ts < config.REFRESH_DISCOUNTS_HOURS * 3600:
            return products
        try:
            products = self.parser.discounts(limit=80)
        except Exception as e:
            log.error("discounts fetch failed: %s", e)
            products = []
        if products:
            _cache_products(products)
            self.db.save_products(products)
            self._discounts_cache = (products, time.time())
        return products

    def safe_send(self, chat_id: int, text: str, **kw) -> Optional[types.Message]:
        try:
            return self.bot.send_message(chat_id, text, **kw)
        except ApiTelegramException as e:
            if e.result and e.result.get("error_code") == 400:
                log.warning("send 400, retrying as plain text: %s", e.description)
                plain = re.sub(r"<[^>]+>", "", text)
                try:
                    return self.bot.send_message(
                        chat_id, plain,
                        reply_markup=kw.get("reply_markup"),
                    )
                except Exception as e2:
                    log.error("plain send failed: %s", e2)
            elif e.result and e.result.get("error_code") == 403:
                log.info("user %s blocked the bot", chat_id)
            return None
        except Exception as e:
            log.error("send_message failed: %s", e)
            return None

    def show_product_card(self, chat_id: int, uid: str, back_cb: str,
                          edit_message_id: Optional[int] = None) -> None:
        p = self.get_product(uid)
        if not p:
            self.safe_send(chat_id, "😕 Не удалось получить товар. Попробуйте позже.",
                           reply_markup=F.back_to_menu_kb())
            return
        is_fav = self.db.is_favorite(chat_id, uid)
        is_watched = self.db.is_watched(chat_id, uid)
        text = F.product_card_html(p, is_fav, is_watched)
        kb = F.product_actions_kb(p, is_fav, is_watched, back_cb=back_cb)
        photo = None
        if p.image_url:
            try:
                photo = io.BytesIO(_download(p.image_url))
            except Exception:
                photo = None
        try:
            if edit_message_id and photo is None:
                self.bot.edit_message_text(text, chat_id, edit_message_id, reply_markup=kb)
                return
            if edit_message_id:
                try:
                    self.bot.delete_message(chat_id, edit_message_id)
                except Exception:
                    pass
            if photo is not None:
                self.bot.send_photo(chat_id, photo, caption=text, reply_markup=kb)
            else:
                self.bot.send_message(chat_id, text, reply_markup=kb)
        except Exception as e:
            log.error("show card failed: %s", e)
            self.safe_send(chat_id, text, reply_markup=kb)

    # ------------------------------------------------------------ handlers

    def _register_handlers(self) -> None:
        bot = self.bot

        @bot.message_handler(commands=["start"])
        def cmd_start(m: types.Message):
            self._awaiting_search.discard(m.chat.id)
            bot.send_chat_action(m.chat.id, "typing")
            bot.send_message(
                m.chat.id,
                f"👋 Привет! Я слежу за ценами в «Пятёрочке».\n\n{F.HELP_TEXT}",
                reply_markup=F.main_menu_kb(),
            )

        @bot.message_handler(commands=["help"])
        def cmd_help(m: types.Message):
            bot.send_message(m.chat.id, F.HELP_TEXT, reply_markup=F.main_menu_kb())

        @bot.message_handler(commands=["find"])
        def cmd_find(m: types.Message):
            q = re.sub(r"^\s*/find\s*", "", m.text or "").strip()
            if q:
                self.do_search(m.chat.id, q)
            else:
                self._awaiting_search.add(m.chat.id)
                bot.send_message(m.chat.id, "✏️ Введите название товара (например: молоко)")

        @bot.message_handler(commands=["sale", "discounts"])
        def cmd_sale(m: types.Message):
            self.show_discounts(m.chat.id)

        @bot.message_handler(commands=["fav", "favorites"])
        def cmd_fav(m: types.Message):
            self.show_favorites(m.chat.id)

        @bot.message_handler(commands=["watches", "notify"])
        def cmd_watches(m: types.Message):
            self.show_watches(m.chat.id)

        @bot.message_handler(content_types=["photo"])
        def on_photo(m: types.Message):
            bot.reply_to(m, "📷 Картинки я пока не распознаю 😅\n"
                            "Напишите название товара текстом — например: кефир")

        @bot.message_handler(func=lambda m: m.chat.id in self._awaiting_search,
                             content_types=["text"])
        def on_search_query(m: types.Message):
            self._awaiting_search.discard(m.chat.id)
            self.do_search(m.chat.id, m.text.strip())

        @bot.message_handler(content_types=["text"])
        def on_text(m: types.Message):
            text = (m.text or "").strip()
            if not text or text.startswith("/"):
                bot.send_message(m.chat.id, "🤔 Не понимаю. Нажмите /start для меню.",
                                 reply_markup=F.main_menu_kb())
                return
            # ссылка на товар?
            mm = re.search(r"pyaterochka\.ru/(?:catalog|product)/([\w\-]+)", text)
            if mm:
                bot.send_message(m.chat.id, "🔗 Распознал ссылку на товар, ищу…")
                results = self.parser.search(mm.group(1).replace("-", " ")[:40], limit=5)
                if results:
                    self.show_results(m.chat.id, results, header=None)
                    return
            self.do_search(m.chat.id, text)

        # ---- callbacks ------------------------------------------------------

        @bot.callback_query_handler(func=lambda c: True)
        def on_callback(c: types.CallbackQuery):
            data = c.data or ""
            chat_id = c.message.chat.id
            mid = c.message.message_id
            try:
                if data == "noop":
                    bot.answer_callback_query(c.id)
                elif data == "menu:main":
                    bot.edit_message_text(
                        "🛒 Главное меню. Что посмотрим?", chat_id, mid,
                        reply_markup=F.main_menu_kb())
                    bot.answer_callback_query(c.id)
                elif data == "menu:search":
                    self._awaiting_search.add(chat_id)
                    bot.answer_callback_query(c.id, "Теперь напишите название товара")
                    bot.send_message(chat_id, "✏️ Введите название товара (например: кофе)")
                elif data == "menu:help":
                    bot.edit_message_text(F.HELP_TEXT, chat_id, mid,
                                          reply_markup=F.main_menu_kb())
                    bot.answer_callback_query(c.id)
                elif data == "menu:discounts":
                    bot.answer_callback_query(c.id, "Обновляю скидки…")
                    self.show_discounts(chat_id)
                elif data == "menu:favorites":
                    bot.answer_callback_query(c.id)
                    self.show_favorites(chat_id)
                elif data == "menu:watches":
                    bot.answer_callback_query(c.id)
                    self.show_watches(chat_id)
                elif data.startswith("disc:p"):
                    bot.answer_callback_query(c.id)
                    self.show_discounts_page(chat_id, int(data.split(":p")[1]), mid)
                elif data.startswith("favlist:p"):
                    bot.answer_callback_query(c.id)
                    self.show_favorites(chat_id, page=int(data.split(":p")[1]), mid=mid)
                elif data.startswith("watchlist:p"):
                    bot.answer_callback_query(c.id)
                    self.show_watches(chat_id, page=int(data.split(":p")[1]), mid=mid)
                elif data.startswith("open:") or data.startswith("favo:") or data.startswith("watc:"):
                    prefix, uid = data.split(":", 1)
                    back = {"open": "menu:main", "favo": "menu:favorites",
                            "watc": "menu:watches"}[prefix]
                    if prefix == "open":
                        back = getattr(self, "_last_list_cb", "menu:discounts")
                    bot.answer_callback_query(c.id)
                    self.show_product_card(chat_id, uid, back_cb=back)
                elif data.startswith("fav:"):
                    _, uid = data.split(":", 1)
                    self.toggle_favorite(chat_id, uid, c.id)
                elif data.startswith("watch:"):
                    _, uid = data.split(":", 1)
                    self.toggle_watch(chat_id, uid, c.id)
                elif data.startswith("unfav:"):
                    _, uid = data.split(":", 1)
                    bot.answer_callback_query(c.id)
                    self.db.remove_favorite(chat_id, uid)
                    self.show_favorites(chat_id, mid=mid)
                elif data.startswith("unwatch:"):
                    _, uid = data.split(":", 1)
                    bot.answer_callback_query(c.id)
                    self.db.remove_watch(chat_id, uid)
                    self.show_watches(chat_id, mid=mid)
                elif data.startswith("hist:"):
                    _, uid = data.split(":", 1)
                    bot.answer_callback_query(c.id)
                    self.show_history(chat_id, uid)
                else:
                    bot.answer_callback_query(c.id)
            except Exception as e:
                log.exception("callback error: %s", e)
                bot.answer_callback_query(c.id, "Упс, ошибка. Попробуйте ещё раз.")

    # ------------------------------------------------------------- screens

    def do_search(self, chat_id: int, query: str) -> None:
        bot = self.bot
        bot.send_chat_action(chat_id, "typing")
        msg = bot.send_message(chat_id, f"⏳ Ищу «{query}» в «Пятёрочке»…")
        try:
            products = self.parser.search(query, limit=20)
        except Exception as e:
            log.error("search error: %s", e)
            products = []
        demo = self.parser.last_source == PyaterochkaParser.SOURCE_DEMO
        try:
            bot.delete_message(chat_id, msg.message_id)
        except Exception:
            pass
        if not products:
            self._awaiting_search.add(chat_id)
            bot.send_message(
                chat_id,
                f"😕 По запросу «{query}» ничего не нашлось.\n"
                f"Попробуйте другое название или нажмите /start",
                reply_markup=F.back_to_menu_kb(),
            )
            return
        self.show_results(chat_id, products,
                          header=F.search_results_header(query, len(products), demo))
        self._last_list_cb = "menu:main"

    def show_results(self, chat_id: int, products: List[Product],
                     header: Optional[str]) -> None:
        _cache_products(products)
        self.db.save_products(products)
        if header:
            self.safe_send(chat_id, header)
        # первые 10 — кнопками, остальные списком
        rest = products[10:]
        self.safe_send(chat_id,
                       "\n".join(F.product_line_html(p, i + 1) for i, p in
                                 enumerate(products[:10])),
                       reply_markup=F.products_list_kb(products, prefix="open"))
        if rest:
            self.safe_send(chat_id,
                           "<i>Ещё:</i>\n" + "\n".join(
                               F.product_line_html(p, i + 11) for i, p in enumerate(rest)))

    def show_discounts(self, chat_id: int, mid: Optional[int] = None) -> None:
        """Экран скидок: картинка топ-предложений + список с пагинацией."""
        bot = self.bot
        bot.send_chat_action(chat_id, "upload_photo")
        products = self.live_discounts()
        demo = self.parser.last_source == PyaterochkaParser.SOURCE_DEMO
        if not products:
            self.safe_send(chat_id,
                           "😕 Сейчас не удалось получить список акций.\n"
                           "Попробуйте позже.", reply_markup=F.back_to_menu_kb())
            return
        # 1) лучшая картинка дня
        try:
            img = render_top_deals_image(products)
            bot.send_photo(
                chat_id,
                io.BytesIO(img),
                caption=f"⚡ Топ-{min(len(products), config.TOP_DEALS_COUNT)} "
                        f"скидок дня в «Пятёрочке»!",
            )
        except Exception as e:
            log.error("deals image render failed: %s", e)
        # 2) полный список
        self.show_discounts_page(chat_id, 0, mid=None)
        _ = demo  # пометка о демо добавлена в шапку страницы

    def show_discounts_page(self, chat_id: int, page: int,
                            mid: Optional[int] = None) -> None:
        products = sorted(self.live_discounts(),
                          key=lambda p: p.discount_percent or 0, reverse=True)
        if not products:
            return
        per = config.PAGE_SIZE
        pages = max(1, (len(products) + per - 1) // per)
        page = max(0, min(page, pages - 1))
        chunk = products[page * per:(page + 1) * per]
        demo = self.parser.last_source == PyaterochkaParser.SOURCE_DEMO
        header = F.discounts_header(len(products), demo)
        body = "\n".join(F.product_line_html(p, page * per + i + 1)
                         for i, p in enumerate(chunk))
        kb = F.pagination_kb(page, pages, "disc")
        # товары этой страницы кликабельны отдельными кнопками
        for p in chunk:
            _kb_insert(kb, 0, types.InlineKeyboardButton(
                f"👉 {F._short(p.name, 34)}", callback_data=f"open:{p.uid}"))
        self._last_list_cb = f"disc:p{page}"
        text = f"{header}\n\n{body}"
        if mid:
            try:
                self.bot.edit_message_text(text, chat_id, mid, reply_markup=kb)
                return
            except Exception:
                pass
        self.safe_send(chat_id, text, reply_markup=kb)

    def toggle_favorite(self, chat_id: int, uid: str,
                       call_id: str) -> None:
        p = self.get_product(uid)
        if not p:
            self.bot.answer_callback_query(call_id, "Товар не найден")
            return
        if self.db.is_favorite(chat_id, uid):
            self.db.remove_favorite(chat_id, uid)
            self.bot.answer_callback_query(call_id, "⭐ Убрано из избранного")
        else:
            self.db.add_favorite(chat_id, uid)
            self.bot.answer_callback_query(call_id, "⭐ Добавлено в избранное!")
        # обновить кнопки текущей карточки
        self.refresh_current_card(chat_id, uid)

    def toggle_watch(self, chat_id: int, uid: str, call_id: str) -> None:
        p = self.get_product(uid)
        if not p:
            self.bot.answer_callback_query(call_id, "Товар не найден")
            return
        if self.db.is_watched(chat_id, uid):
            self.db.remove_watch(chat_id, uid)
            self.bot.answer_callback_query(call_id, "🔕 Подписка отменена")
        else:
            self.db.add_watch(Watch(
                chat_id=chat_id, product_uid=uid, last_price=p.price,
                created_at=int(time.time()),
            ))
            self.db.add_history_point(uid, p.price)
            self.bot.answer_callback_query(call_id, "🔔 Теперь я слежу за ценой!")
            self.safe_send(chat_id, F.watch_added_html(p))
        self.refresh_current_card(chat_id, uid)

    def refresh_current_card(self, chat_id: int, uid: str) -> None:
        """Перерисовать последнюю карточку товара после fav/watch-действия."""
        p = _product_cache.get(uid)
        if not p:
            return
        # находим последнее сообщение с кнопкой fav:uid — просто шлём свежую карточку
        # (edit невозможен без id сообщения; дубликат редок и понятнее)
        is_fav = self.db.is_favorite(chat_id, uid)
        is_watched = self.db.is_watched(chat_id, uid)
        try:
            self.bot.send_message(
                chat_id,
                F.product_card_html(p, is_fav, is_watched),
                reply_markup=F.product_actions_kb(
                    p, is_fav, is_watched,
                    back_cb=getattr(self, "_last_list_cb", "menu:main")),
            )
        except Exception as e:
            log.debug("refresh card: %s", e)

    def show_favorites(self, chat_id: int, page: int = 0,
                       mid: Optional[int] = None) -> None:
        uids = self.db.list_favorites(chat_id)
        if not uids:
            text = ("⭐ Избранное пусто.\n\nОткройте любой товар (поиск или скидки) "
                    "и нажмите «В избранное».")
            kb = F.back_to_menu_kb()
            if mid:
                try:
                    self.bot.edit_message_text(text, chat_id, mid, reply_markup=kb)
                    return
                except Exception:
                    pass
            self.safe_send(chat_id, text, reply_markup=kb)
            return
        per = config.PAGE_SIZE
        pages = max(1, (len(uids) + per - 1) // per)
        page = max(0, min(page, pages - 1))
        lines = []
        chunk_uids = uids[page * per:(page + 1) * per]
        for i, uid in enumerate(chunk_uids, start=page * per + 1):
            p = self.get_product(uid)
            if p:
                lines.append(F.product_line_html(p, i))
        text = F.favorites_header(len(uids)) + "\n\n" + "\n".join(lines)
        kb = F.pagination_kb(page, pages, "favlist")
        for uid in chunk_uids:
            p = _product_cache.get(uid) or self.db.get_product(uid)
            if p:
                _kb_insert(kb, 0, types.InlineKeyboardButton(
                    f"👉 {F._short(p.name, 30)}", callback_data=f"favo:{uid}"))
                _kb_insert(kb, 1, types.InlineKeyboardButton(
                    f"🗑 Убрать {F._short(p.name, 24)}", callback_data=f"unfav:{uid}"))
        self._last_list_cb = f"menu:favorites"
        if mid:
            try:
                self.bot.edit_message_text(text, chat_id, mid, reply_markup=kb)
                return
            except Exception:
                pass
        self.safe_send(chat_id, text, reply_markup=kb)

    def show_watches(self, chat_id: int, page: int = 0,
                     mid: Optional[int] = None) -> None:
        watches = [w for w in self.db.list_watches(chat_id)]
        if not watches:
            text = ("🔔 Подписок пока нет.\n\nОткройте товар и нажмите "
                    "«Следить за ценой» — я сообщу при любом изменении цены.")
            kb = F.back_to_menu_kb()
            if mid:
                try:
                    self.bot.edit_message_text(text, chat_id, mid, reply_markup=kb)
                    return
                except Exception:
                    pass
            self.safe_send(chat_id, text, reply_markup=kb)
            return
        per = config.PAGE_SIZE
        pages = max(1, (len(watches) + per - 1) // per)
        page = max(0, min(page, pages - 1))
        lines = []
        chunk = watches[page * per:(page + 1) * per]
        for i, w in enumerate(chunk, start=page * per + 1):
            p = self.get_product(w.product_uid)
            name = p.name if p else w.product_uid
            cur = p.price if p else w.last_price
            delta = cur - w.last_price
            sign = "📉" if delta < 0 else ("📈" if delta > 0 else "⏸")
            lines.append(
                f"{i}. <b>{F._short(name, 44)}</b>\n   "
                f"{sign} {cur:,.2f} ₽ (при подписке было {w.last_price:,.2f} ₽)".replace(",", " ")
            )
        text = F.watches_header(len(watches)) + "\n\n" + "\n".join(lines)
        kb = F.pagination_kb(page, pages, "watchlist")
        for w in chunk:
            p = _product_cache.get(w.product_uid) or self.db.get_product(w.product_uid)
            nm = F._short(p.name, 28) if p else w.product_uid
            _kb_insert(kb, 0, types.InlineKeyboardButton(
                f"👉 {nm}", callback_data=f"watc:{w.product_uid}"))
            _kb_insert(kb, 1, types.InlineKeyboardButton(
                f"🗑 Отписаться · {nm}", callback_data=f"unwatch:{w.product_uid}"))
        self._last_list_cb = "menu:watches"
        if mid:
            try:
                self.bot.edit_message_text(text, chat_id, mid, reply_markup=kb)
                return
            except Exception:
                pass
        self.safe_send(chat_id, text, reply_markup=kb)

    def show_history(self, chat_id: int, uid: str) -> None:
        p = self.get_product(uid)
        if not p:
            self.safe_send(chat_id, "Товар не найден.", reply_markup=F.back_to_menu_kb())
            return
        hist = self.db.get_history(uid, limit=30)
        if len(hist) < 2:
            # зафиксируем текущую точку и предупредим
            self.db.add_history_point(uid, p.price)
            self.safe_send(
                chat_id,
                f"📉 История цены «{p.name}»:\n\n"
                f"Пока накоплена только одна точка ({p.price:,.2f} ₽ сегодня).\n"
                f"Подпишитесь на цену 🔔 — и через пару проверок здесь появится график.".replace(",", " "),
                reply_markup=F.product_actions_kb(
                    p, self.db.is_favorite(chat_id, uid),
                    self.db.is_watched(chat_id, uid),
                    back_cb=getattr(self, "_last_list_cb", "menu:main")),
            )
            return
        mm = self.db.min_max_price(uid)
        lines = [time.strftime("%d.%m %H:%M", time.localtime(h.ts)) + f" — {h.price:,.2f} ₽"
                 for h in hist[-10:]]
        text = (
            f"📉 <b>История цены: {p.name}</b>\n\n" + "\n".join(lines)
        ).replace(",", " ")
        if mm:
            text += f"\n\nМинимум: {mm[0]:,.2f} ₽ · Максимум: {mm[1]:,.2f} ₽".replace(",", " ")
        self.safe_send(chat_id, text,
                       reply_markup=F.product_actions_kb(
                           p, self.db.is_favorite(chat_id, uid),
                           self.db.is_watched(chat_id, uid),
                           back_cb=getattr(self, "_last_list_cb", "menu:main")))

    # ----------------------------------------------------- price checker

    def check_prices(self) -> int:
        """Обход всех подписок: обновить цены и разослать уведомления.

        Возвращает число отправленных уведомлений.
        """
        watches = self.db.list_watches()
        if not watches:
            return 0
        by_uid: Dict[str, List[Watch]] = {}
        for w in watches:
            by_uid.setdefault(w.product_uid, []).append(w)
        notified = 0
        for uid, ws in by_uid.items():
            p = self.get_product(uid)
            if not p:
                continue
            self.db.add_history_point(uid, p.price)
            for w in ws:
                old = w.last_price
                new = p.price
                if abs(new - old) < 0.01:
                    continue
                pct = abs(new - old) / old * 100 if old else 100
                if pct < w.threshold_percent:
                    continue
                if new > old and not w.notify_on_increase:
                    self.db.update_watch_price(w.chat_id, uid, new)
                    continue
                html = F.price_change_html(p.name, old, new, p.unit)
                kb = F.product_actions_kb(
                    p, self.db.is_favorite(w.chat_id, uid), True,
                    back_cb="menu:watches")
                if self.safe_send(w.chat_id, html, reply_markup=kb):
                    notified += 1
                self.db.update_watch_price(w.chat_id, uid, new)
        return notified

    def poll(self, timeout: int = 30) -> None:
        self.bot.polling(none_stop=False, timeout=timeout, long_polling_timeout=timeout)


def _download(url: str) -> bytes:
    import requests
    r = requests.get(url, timeout=config.HTTP_TIMEOUT,
                     headers={"User-Agent": config.USER_AGENTS[0]})
    r.raise_for_status()
    return r.content
