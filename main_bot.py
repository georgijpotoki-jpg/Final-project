"""Головний модуль запуску Telegram-бота для моніторингу цін."""

import asyncio
import logging
import os
import sys

from bot import PriceTrackerBot
from config_manager import ConfigManager
from parser import PriceParser


def setup_logging() -> None:
    """Налаштовує формат виведення логів у консоль."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


async def main() -> None:
    """Ініціалізує компоненти системи та запускає бота."""
    setup_logging()
    token = os.getenv("BOT_TOKEN", "8882226833:AAEoTosmzks0ggRUsMhZ86fHwxKQhpBUZq8")

    if token == "8882226833:AAEoTosmzks0ggRUsMhZ86fHwxKQhpBUZq8" or not token.strip():
        logging.critical("Не задано токен Telegram-бота (змінна оточення BOT_TOKEN).")
        sys.exit(1)

    config_manager = ConfigManager("config.json")
    price_parser = PriceParser()
    tracker_bot = PriceTrackerBot(token=token, config=config_manager, parser=price_parser)

    logging.info("Бот успішно запущений і готовий до роботи.")
    await tracker_bot.run()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logging.info("Роботу програми зупинено користувачем.")
