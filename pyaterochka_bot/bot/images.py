"""Рендеринг картинки «Лучшие предложения дня» (Pillow)."""
from __future__ import annotations

import io
import textwrap
from typing import List, Optional

from PIL import Image, ImageDraw, ImageFont

from pyaterochka_bot.config import IMAGE_WIDTH, TOP_DEALS_COUNT
from pyaterochka_bot.models import Product

# --- Палитра в стиле «Пятёрочки» -------------------------------------------
RED = (230, 0, 18)          # фирменный красный
DARK_RED = (176, 0, 15)
ORANGE = (255, 122, 0)
BG = (247, 247, 250)
CARD_BG = (255, 255, 255)
TEXT = (33, 33, 41)
GREY = (120, 120, 132)
GREEN = (16, 145, 79)

_FONT_DIR = "/usr/share/fonts/truetype/dejavu"


def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    try:
        return ImageFont.truetype(f"{_FONT_DIR}/{name}", size)
    except OSError:
        return ImageFont.load_default()


def fmt_price(v: float) -> str:
    """'1 234.99' -> '1 234 ₽ 99'."""
    s = f"{v:,.2f}".replace(",", " ")
    rub, kop = s.split(".")
    return f"{rub} ₽ {kop}"


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> List[str]:
    words = text.split()
    lines: List[str] = []
    cur = ""
    for w in words:
        trial = (cur + " " + w).strip()
        if draw.textlength(trial, font=font) <= max_width:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines[:2]  # максимум 2 строки


def render_top_deals_image(
    products: List[Product],
    title: str = "ЛУЧШИЕ ПРЕДЛОЖЕНИЯ ДНЯ",
    subtitle: Optional[str] = None,
    max_items: int = TOP_DEALS_COUNT,
) -> bytes:
    """Возвращает PNG-картинку со скидочными товарами (top по % скидки)."""
    deals = sorted(
        [p for p in products if p.discount_percent],
        key=lambda p: p.discount_percent or 0,
        reverse=True,
    )[:max_items]

    W = IMAGE_WIDTH
    header_h = 150
    row_h = 128
    footer_h = 64
    pad = 24
    H = header_h + pad + len(deals) * (row_h + 14) + footer_h

    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    # --- Шапка ---------------------------------------------------------------
    d.rectangle([0, 0, W, header_h], fill=RED)
    d.polygon([(0, header_h), (W, header_h - 26), (W, header_h)], fill=DARK_RED)

    f_big = _font(46)
    f_small = _font(20, bold=False)
    d.text((pad, 28), "⚡ " + title, font=f_big, fill=(255, 255, 255))
    sub = subtitle or "Пятёрочка · актуальные скидки"
    d.text((pad + 4, 92), sub, font=f_small, fill=(255, 220, 220))

    # большая «5» справа
    f_five = _font(110)
    five_w = d.textlength("5", font=f_five)
    d.text((W - five_w - pad - 10, 14), "5", font=f_five, fill=(255, 255, 255))
    d.ellipse(
        [W - five_w - pad - 34, 6, W - pad + 10, 130],
        outline=(255, 255, 255),
        width=5,
    )

    y = header_h + pad // 2
    f_name = _font(24)
    f_price = _font(34)
    f_old = _font(20, bold=False)
    f_badge = _font(26)
    f_cat = _font(17, bold=False)

    if not deals:
        d.text(
            (W // 2 - 220, y + 40),
            "Сейчас нет товаров со скидкой 😔",
            font=f_name,
            fill=GREY,
        )
        y += row_h * 2
    else:
        for i, p in enumerate(deals, 1):
            x0, x1 = pad, W - pad
            card_rect = [x0, y, x1, y + row_h]
            d.rounded_rectangle(card_rect, radius=18, fill=CARD_BG,
                                outline=(235, 235, 240), width=1)

            # номер
            d.ellipse([x0 + 14, y + row_h // 2 - 20, x0 + 54, y + row_h // 2 + 20],
                      fill=ORANGE)
            num_w = d.textlength(str(i), font=f_badge)
            d.text((x0 + 34 - num_w / 2, y + row_h // 2 - 17), str(i),
                   font=f_badge, fill=(255, 255, 255))

            # название и категория
            name_x = x0 + 72
            max_name_w = x1 - name_x - 210
            lines = _wrap(d, p.name, f_name, max_name_w)
            ty = y + 20
            for ln in lines:
                d.text((name_x, ty), ln, font=f_name, fill=TEXT)
                ty += 30
            if p.category:
                d.text((name_x, y + row_h - 34), p.category.upper(),
                       font=f_cat, fill=GREY)

            # цены (справа)
            price_txt = fmt_price(p.price)
            pw = d.textlength(price_txt, font=f_price)
            d.text((x1 - 24 - pw, y + 22), price_txt, font=f_price, fill=GREEN)
            if p.old_price:
                old_txt = fmt_price(p.old_price)
                ow = d.textlength(old_txt, font=f_old)
                ox = x1 - 24 - ow
                d.text((ox, y + 68), old_txt, font=f_old, fill=GREY)
                d.line([(ox - 4, y + 78), (ox + ow + 4, y + 78)], fill=RED, width=2)

            # бейдж скидки
            disc = f"-{p.discount_percent}%"
            dw = d.textlength(disc, font=f_badge)
            bx1 = x1 - 24
            by1 = y + row_h - 46
            d.rounded_rectangle([bx1 - dw - 24, by1, bx1, by1 + 36],
                                radius=12, fill=RED)
            d.text((bx1 - dw - 12, by1 + 3), disc, font=f_badge,
                   fill=(255, 255, 255))

            y += row_h + 14

    # --- Подвал ----------------------------------------------------------------
    d.rectangle([0, H - footer_h, W, H], fill=(235, 235, 242))
    f_foot = _font(18, bold=False)
    d.text((pad, H - footer_h + 10),
           "Открой меню «💸 Скидки», чтобы увидеть все акции",
           font=f_foot, fill=GREY)
    note = "Цены могут отличаться в зависимости от магазина"
    nw = d.textlength(note, font=f_foot)
    d.text((W - pad - nw, H - footer_h + 10), note, font=f_foot, fill=GREY)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_price_chart(history: List[tuple], product: Product, path: str) -> Optional[str]:
    """Мини-график цены товара (для карточки/уведомлений). Возвращает путь к PNG."""
    if len(history) < 2:
        return None
    W, H = 640, 300
    m = 40
    img = Image.new("RGB", (W, H), CARD_BG)
    d = ImageDraw.Draw(img)
    prices = [p for _, p in history]
    lo, hi = min(prices), max(prices)
    span = (hi - lo) or 1.0
    pts = []
    n = len(history)
    for i, (_, pr) in enumerate(history):
        x = m + (W - 2 * m) * (i / max(n - 1, 1))
        yy = H - m - (H - 2 * m) * ((pr - lo) / span)
        pts.append((x, yy))
    d.line(pts, fill=RED, width=4, joint="curve")
    for (x, yy), (_, pr) in zip(pts, history):
        d.ellipse([x - 5, yy - 5, x + 5, yy + 5], fill=DARK_RED)
        d.text((x - 28, yy - 26), f"{pr:.0f}₽", font=_font(15, bold=False), fill=TEXT)
    f = _font(18)
    d.text((m, 8), product.name[:48], font=f, fill=TEXT)
    img.save(path)
    return path
