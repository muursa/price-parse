#!/usr/bin/env python3
"""Интеграционный тест без сети: эмулируем Telegram через мок bot.send_message.

Проверяем: поиск, экран скидок (картинка!), избранное, подписки,
рассылку уведомлений об изменении цены, историю.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import types as pytypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pyaterochka_bot import config

_tmp = tempfile.mkdtemp()
config.DATA_DIR = Path(_tmp)
config.DB_PATH = config.DATA_DIR / "test.db"

from pyaterochka_bot.bot.main import BotApp
from pyaterochka_bot.storage.database import Database
from telebot import types

SENT = []  # (chat_id, kind, text, reply_markup, extra)


def make_app():
    app = BotApp.__new__(BotApp)
    app.db = Database(config.DB_PATH)
    from pyaterochka_bot.parser.p5_parser import PyaterochkaParser
    app.parser = PyaterochkaParser()
    app._awaiting_search = set()
    app._discounts_cache = ([], 0.0)
    app._last_list_cb = "menu:main"

    fake = pytypes.SimpleNamespace()

    def _msg(chat_id, text):
        class M:  # простой стаб вместо types.Message
            pass
        m = M()
        m.message_id = len(SENT)
        m.chat = pytypes.SimpleNamespace(id=chat_id, type="private")
        m.date = int(time.time())
        m.text = text or ""
        return m

    def send_message(chat_id, text, reply_markup=None, **kw):
        SENT.append((chat_id, "text", text, reply_markup, 0))
        return _msg(chat_id, text)

    def send_photo(chat_id, photo, caption=None, reply_markup=None, **kw):
        data = photo.getvalue() if hasattr(photo, "getvalue") else (photo.data if hasattr(photo, "data") else photo)
        SENT.append((chat_id, "photo", caption or "", reply_markup, len(data)))
        return _msg(chat_id, caption)

    fake.send_message = send_message
    fake.send_photo = send_photo
    fake.send_chat_action = lambda *a, **k: None
    fake.reply_to = lambda m, t, **k: SENT.append((m.chat.id, "text", t, None, 0))
    fake.edit_message_text = lambda text, chat_id, mid, reply_markup=None, **k: SENT.append((chat_id, "edit", text, reply_markup, 0))
    fake.delete_message = lambda *a, **k: None
    fake.answer_callback_query = lambda *a, **k: None
    fake.set_my_commands = lambda *a, **k: None
    app.bot = fake
    return app


def kb_texts(kb):
    out = []
    if kb is None:
        return out
    for row in kb.keyboard:
        for b in row:
            out.append(b.text)
    return out


def main():
    CHAT = 111
    app = make_app()

    # --- Поиск --------------------------------------------------------------
    app.do_search(CHAT, "молоко")
    texts = [t for (_, k, t, *_) in SENT if k == "text"]
    assert any("олоко" in t for t in texts), "поиск ничего не нашёл"
    print("✔ поиск работает, сообщений:", len(SENT))

    # --- Скидки + картинка ----------------------------------------------------
    n_before = len(SENT)
    app.show_discounts(CHAT)
    photos = [s for s in SENT[n_before:] if s[1] == "photo"]
    assert photos, "нет картинки топ-предложений!"
    assert photos[0][4] > 5000, "картинка слишком маленькая"
    open("/tmp/test_deals.png", "wb").write(
        __import__("pyaterochka_bot.bot.images", fromlist=["x"]).render_top_deals_image(
            app.live_discounts()))
    print(f"✔ скидки: картинка отправлена ({photos[0][4]} bytes)")

    # --- Избранное ------------------------------------------------------------
    deals = app.live_discounts()
    p = deals[0]
    assert app.db.add_favorite(CHAT, p.uid)
    assert app.db.is_favorite(CHAT, p.uid)
    app.show_favorites(CHAT)
    last_text = [t for (_, k, t, *_) in SENT if k in ("text", "edit")][-1]
    assert p.name[:20] in last_text, "избранное не показывает товар"
    assert any("Убрать" in x for x in kb_texts(SENT[-1][3])), "нет кнопки удаления"
    print("✔ избранное: добавление/просмотр/кнопка удаления")

    # --- Подписка на цену -------------------------------------------------------
    w_p = deals[1]
    app.toggle_watch(CHAT, w_p.uid, "call1")
    assert app.db.is_watched(CHAT, w_p.uid)
    app.show_watches(CHAT)
    print("✔ подписка создана и отображается в списке")

    # --- Симулируем изменение цены -> уведомление -------------------------------
    app.db.update_watch_price(CHAT, w_p.uid, round(w_p.price * 1.2, 2))
    n_before = len(SENT)
    notified = app.check_prices()
    notif_texts = [t for (_, k, t, *_) in SENT[n_before:] if k == "text"]
    assert notified >= 1 and any("ЦЕНА ИЗМЕНИЛАСЬ" in t for t in notif_texts), \
        f"уведомление не пришло (notified={notified}, texts={notif_texts})"
    print("✔ уведомление об изменении цены доставлено")

    # --- История ----------------------------------------------------------------
    app.db.add_history_point(w_p.uid, round(w_p.price * 1.05, 2))
    hist = app.db.get_history(w_p.uid)
    assert len(hist) >= 2
    app.show_history(CHAT, w_p.uid)
    print("✔ история цен")

    print("\nВСЕ ТЕСТЫ ПРОЙДЕНЫ ✅")


if __name__ == "__main__":
    main()
