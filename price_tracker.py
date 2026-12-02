"""Telegram price tracker with JSON persistence and CSS-selector scraping."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

load_dotenv()
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

DATA_FILE = Path(os.getenv("DATA_FILE", "products.json"))
CHECK_INTERVAL = max(60, int(os.getenv("CHECK_INTERVAL_SECONDS", "3600")))
TIMEOUT = 15
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; PriceTracker/1.0)"}


@dataclass
class Product:
    url: str
    selector: str
    chat_id: int
    last_price: float | None = None
    currency: str = ""
    title: str = "Товар"
    checked_at: str | None = None


def read_products() -> list[Product]:
    """Read stored products; report a damaged file clearly instead of overwriting it."""
    if not DATA_FILE.exists():
        return []
    try:
        payload = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            raise ValueError("кореневе значення має бути списком")
        products = []
        for number, item in enumerate(payload, start=1):
            if not isinstance(item, dict):
                raise ValueError(f"запис №{number} має бути об’єктом")
            product = Product(**item)
            if not isinstance(product.url, str) or not isinstance(product.selector, str):
                raise ValueError(f"запис №{number} має некоректне посилання або CSS-селектор")
            if not isinstance(product.chat_id, int):
                raise ValueError(f"запис №{number} має некоректний chat_id")
            if product.last_price is not None and (
                not isinstance(product.last_price, (int, float))
                or not math.isfinite(product.last_price)
                or product.last_price < 0
            ):
                raise ValueError(f"запис №{number} має некоректну ціну")
            products.append(product)
        return products
    except (OSError, json.JSONDecodeError, TypeError, ValueError, KeyError) as exc:
        raise RuntimeError(f"Не вдалося прочитати {DATA_FILE}: {exc}") from exc


def write_products(products: list[Product]) -> None:
    """Atomically save products, keeping the previous file if writing fails."""
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp_file = DATA_FILE.with_suffix(DATA_FILE.suffix + ".tmp")
    temp_file.write_text(json.dumps([asdict(p) for p in products], ensure_ascii=False, indent=2), encoding="utf-8")
    temp_file.replace(DATA_FILE)


def parse_price(text: str) -> tuple[float, str]:
    cleaned = text.replace("\u00a0", " ").strip()
    match = re.search(r"\d[\d\s.,]*\d|\d", cleaned)
    if not match:
        raise ValueError(f"Ціну не знайдено в тексті: {text[:100]!r}")
    raw = re.sub(r"\s", "", match.group())
    # The rightmost separator is treated as decimal when both formats occur.
    if "," in raw and "." in raw:
        decimal = "," if raw.rfind(",") > raw.rfind(".") else "."
        raw = raw.replace("." if decimal == "," else ",", "").replace(decimal, ".")
    elif "," in raw or "." in raw:
        sep = "," if "," in raw else "."
        tail = raw.rsplit(sep, 1)[1]
        raw = raw.replace(sep, ".") if len(tail) in (1, 2) else raw.replace(sep, "")
    value = float(raw)
    if value < 0:
        raise ValueError("Ціна не може бути від’ємною")
    currency_match = re.search(r"(₴|грн\.?|€|\$|USD|EUR|UAH|₽|руб\.?)", cleaned, re.I)
    return value, currency_match.group(1) if currency_match else ""


def fetch_product(product: Product) -> tuple[float, str, str]:
    parsed = urlparse(product.url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Потрібне коректне посилання, що починається з http:// або https://")
    response = requests.get(product.url, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    try:
        node = soup.select_one(product.selector)
    except Exception as exc:
        raise ValueError(f"Некоректний CSS-селектор {product.selector!r}: {exc}") from exc
    if node is None:
        raise ValueError(f"На сторінці не знайдено CSS-селектор {product.selector!r}")
    price, currency = parse_price(node.get("content") or node.get_text(" ", strip=True))
    title = soup.title.get_text(" ", strip=True) if soup.title else product.title
    return price, currency, title


def product_line(index: int, p: Product) -> str:
    price = f"{p.last_price:g} {p.currency}".strip() if p.last_price is not None else "ще не перевірено"
    return f"{index}. {p.title} — {price}\n{p.url}\nСелектор: {p.selector}"


async def add_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_chat or not update.message:
        return
    args = context.args
    if len(args) < 2:
        await update.message.reply_text("Формат: /add <URL> <CSS-селектор ціни>\nПриклад: /add https://shop.example/item .price")
        return
    try:
        candidate = Product(url=args[0], selector=" ".join(args[1:]), chat_id=update.effective_chat.id)
        if not candidate.selector.strip():
            raise ValueError("CSS-селектор не може бути порожнім")
        price, currency, title = await asyncio.to_thread(fetch_product, candidate)
        candidate.last_price, candidate.currency, candidate.title = price, currency, title
        candidate.checked_at = datetime.now(timezone.utc).isoformat()
        products = read_products()
        if any(
            p.chat_id == candidate.chat_id and p.url == candidate.url and p.selector == candidate.selector
            for p in products
        ):
            await update.message.reply_text("Цей товар уже є у вашому списку.")
            return
        products.append(candidate)
        write_products(products)
        await update.message.reply_text(
            f"Додано: {title}\nПоточна ціна: {price:g} {currency}\n"
            f"Перевірятиму приблизно раз на {CHECK_INTERVAL // 60} хв."
        )
    except (requests.RequestException, ValueError, RuntimeError, OSError) as exc:
        logger.warning("Could not add product: %s", exc)
        await update.message.reply_text(f"Не вдалося додати товар: {exc}")


async def list_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_chat or not update.message:
        return
    try:
        owned = [p for p in read_products() if p.chat_id == update.effective_chat.id]
        items = list(enumerate(owned, 1))
        await update.message.reply_text("\n\n".join(product_line(i, p) for i, p in items) if items else "Список товарів порожній.")
    except RuntimeError as exc:
        await update.message.reply_text(str(exc))


async def remove_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_chat or not update.message:
        return
    if len(context.args) != 1 or not context.args[0].isdigit():
        await update.message.reply_text("Формат: /remove <номер із /list>")
        return
    try:
        products = read_products()
        owned = [(i, p) for i, p in enumerate(products) if p.chat_id == update.effective_chat.id]
        number = int(context.args[0])
        if number < 1 or number > len(owned):
            await update.message.reply_text("Товар із таким номером не знайдений.")
            return
        _, removed = owned[number - 1]
        products.remove(removed)
        write_products(products)
        await update.message.reply_text(f"Видалено: {removed.title}")
    except (RuntimeError, OSError) as exc:
        await update.message.reply_text(f"Не вдалося змінити список: {exc}")


async def check_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_chat or not update.message:
        return
    await update.message.reply_text("Перевіряю ваші товари…")
    await check_prices(context.application, only_chat=update.effective_chat.id)


async def check_prices(application: Application, only_chat: int | None = None) -> None:
    try:
        products = read_products()
    except RuntimeError:
        logger.exception("Price check skipped: data file cannot be read")
        return
    changed = False
    for p in products:
        if only_chat is not None and p.chat_id != only_chat:
            continue
        try:
            price, currency, title = await asyncio.to_thread(fetch_product, p)
            old_price, old_currency = p.last_price, p.currency
            p.last_price, p.currency, p.title = price, currency or p.currency, title
            p.checked_at = datetime.now(timezone.utc).isoformat()
            changed = True
            if old_price is not None and price < old_price:
                await application.bot.send_message(
                    p.chat_id,
                    f"Ціна знизилася!\n{title}\n{old_price:g} {old_currency} → {price:g} {p.currency}\n{p.url}",
                )
        except (requests.RequestException, ValueError) as exc:
            logger.warning("Price check failed for %s: %s", p.url, exc)
            try:
                await application.bot.send_message(p.chat_id, f"Не вдалося перевірити товар: {p.url}\nПричина: {exc}")
            except Exception:
                logger.exception("Could not notify chat %s", p.chat_id)
        except Exception:
            logger.exception("Unexpected error checking %s", p.url)
    if changed:
        try:
            write_products(products)
        except OSError:
            logger.exception("Could not persist updated prices")


async def scheduled_check(context: ContextTypes.DEFAULT_TYPE) -> None:
    await check_prices(context.application)


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.message:
        await update.message.reply_text("Вітаю! Я стежу за цінами. Команди: /add, /list, /remove, /check, /help")


def main() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("Задайте TELEGRAM_BOT_TOKEN у файлі .env або змінних середовища.")
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", start_command))
    app.add_handler(CommandHandler("add", add_command))
    app.add_handler(CommandHandler("list", list_command))
    app.add_handler(CommandHandler("remove", remove_command))
    app.add_handler(CommandHandler("check", check_command))
    if app.job_queue is None:
        raise SystemExit("Планувальник недоступний. Встановіть залежності з requirements.txt.")
    app.job_queue.run_repeating(scheduled_check, interval=CHECK_INTERVAL, first=10)
    logger.info("Price tracker started; checking every %s seconds", CHECK_INTERVAL)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
