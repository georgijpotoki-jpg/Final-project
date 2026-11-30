"""Модуль Telegram-бота для управління списком товарів та сповіщення про знижки."""

import asyncio
import logging
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message

from config_manager import ConfigManager
from parser import PriceParser

logger = logging.getLogger(__name__)


class PriceTrackerBot:
    """Клас, що інкапсулює логіку Telegram-бота та фонового моніторингу."""

    def __init__(self, token: str, config: ConfigManager, parser: PriceParser) -> None:
        """Ініціалізує екземпляр бота та реєструє обробники команд."""
        self.bot = Bot(token=token)
        self.dp = Dispatcher()
        self.config = config
        self.parser = parser
        self._register_handlers()

    def _register_handlers(self) -> None:
        """Прив'язує команди Telegram до методів класу."""
        self.dp.message.register(self.cmd_start, Command("start", "help"))
        self.dp.message.register(self.cmd_add, Command("add"))
        self.dp.message.register(self.cmd_list, Command("list"))
        self.dp.message.register(self.cmd_delete, Command("del"))
        self.dp.message.register(self.cmd_check_now, Command("check"))
        self.dp.message.register(self.handle_raw_url, F.text.startswith("http"))

    async def cmd_start(self, message: Message) -> None:
        """Обробляє команду /start та виводить інструкцію."""
        text = (
            "👋 **Бот моніторингу цін**\n\n"
            "Надішліть посилання на товар або скористайтеся командами:\n"
            "• `/add <посилання>` — додати товар для відстеження\n"
            "• `/list` — переглянути ваші товари та поточні ціни\n"
            "• `/del <номер>` — видалити товар зі списку\n"
            "• `/check` — перевірити всі ціни прямо зараз"
        )
        await message.answer(text, parse_mode="Markdown")

    async def cmd_add(self, message: Message) -> None:
        """Додає товар за командою /add <url>."""
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2:
            await message.answer("⚠️ Вкажіть посилання після команди. Приклад:\n`/add https://...`", parse_mode="Markdown")
            return
        await self._process_new_url(message, parts[1].strip())

    async def handle_raw_url(self, message: Message) -> None:
        """Дозволяє додавати товар просто відправивши посилання у чат."""
        if message.text:
            await self._process_new_url(message, message.text.strip())

    async def _process_new_url(self, message: Message, url: str) -> None:
        """Валідує посилання, парсить початкову ціну та зберігає в конфігурацію."""
        if not self.parser.is_valid_url(url):
            await message.answer("❌ Некоректне посилання. Перевірте формат URL.")
            return

        status_msg = await message.answer("⏳ Перевіряю сторінку товару...")
        product = await self.parser.fetch_product(url)

        if not product:
            await status_msg.edit_text(
                "❌ Не вдалося отримати ціну з цієї сторінки.\n"
                "Можливо, сайт блокує запити або структура сторінки не підтримується."
            )
            return

        added = self.config.add_product(message.from_user.id, url, product.title, product.price)
        if added:
            await status_msg.edit_text(
                f"✅ Товар додано!\n\n📦 **{product.title}**\n💰 Поточна ціна: **{product.price:.2f}**",
                parse_mode="Markdown"
            )
        else:
            await status_msg.edit_text("ℹ️ Цей товар уже є у вашому списку відстеження.")

    async def cmd_list(self, message: Message) -> None:
        """Виводить список усіх товарів користувача."""
        products = self.config.get_user_products(message.from_user.id)
        if not products:
            await message.answer("📭 Ваш список відстеження порожній. Надішліть посилання на товар.")
            return

        lines = ["📋 **Ваші товари:**\n"]
        for idx, item in enumerate(products, start=1):
            lines.append(f"{idx}. [{item['title']}]({item['url']}) — **{item['last_price']:.2f}**")

        await message.answer("\n".join(lines), parse_mode="Markdown", disable_web_page_preview=True)

    async def cmd_delete(self, message: Message) -> None:
        """Видаляє товар за його порядковим номером у списку."""
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].isdigit():
            await message.answer("⚠️ Вкажіть номер товару зі списку. Наприклад: `/del 1`", parse_mode="Markdown")
            return

        index = int(parts[1]) - 1
        removed_title = self.config.remove_product(message.from_user.id, index)
        if removed_title:
            await message.answer(f"🗑 Видалено: **{removed_title}**", parse_mode="Markdown")
        else:
            await message.answer("❌ Товару з таким номером не існує.")

    async def cmd_check_now(self, message: Message) -> None:
        """Запускає позачергову перевірку цін для поточного користувача."""
        await message.answer("🔄 Запускаю перевірку актуальних цін...")
        await self.check_prices_for_user(message.from_user.id)
        await message.answer("✅ Перевірку завершено.")

    async def check_prices_for_user(self, user_id: int) -> None:
        """Перевіряє всі товари користувача та надсилає сповіщення при зниженні ціни."""
        products = self.config.get_user_products(user_id)
        for item in products:
            info = await self.parser.fetch_product(item["url"])
            if not info:
                continue  

            old_price = self.config.compare_and_update_price(user_id, item["url"], info.price)
            if old_price is not None:
                diff = old_price - info.price
                alert = (
                    f"🔥 **ЦІНА ЗНИЗИЛАСЯ!**\n\n"
                    f"📦 {item['title']}\n"
                    f"📉 Було: ~~{old_price:.2f}~~ → Стало: **{info.price:.2f}** (економія {diff:.2f})\n"
                    f"🔗 [Перейти до магазину]({item['url']})"
                )
                try:
                    await self.bot.send_message(user_id, alert, parse_mode="Markdown")
                except Exception as exc:
                    logger.error("Не вдалося надіслати повідомлення користувачу %s: %s", user_id, exc)

    async def monitoring_loop(self) -> None:
        """Фоновий нескінченний цикл періодичної перевірки всіх товарів."""
        while True:
            data = self.config.load_data()
            interval_sec = max(1, int(data.get("check_interval_minutes", 60))) * 60
            await asyncio.sleep(interval_sec)

            logger.info("Запуск планової перевірки цін...")
            for user_id_str in list(data.get("users", {}).keys()):
                await self.check_prices_for_user(int(user_id_str))

    async def run(self) -> None:
        """Запускає паралельно фоновий моніторинг та опитування серверів Telegram."""
        asyncio.create_task(self.monitoring_loop())
        await self.dp.start_polling(self.bot)
