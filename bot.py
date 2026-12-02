import asyncio
import logging
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from storage import load_data, save_data
from parser import fetch_product_info

BOT_TOKEN = "8882226833:AAEoTosmzks0ggRUsMhZ86fHwxKQhpBUZq8"

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()


@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    """Вітання та інструкція."""
    await message.answer(
        "Привіт! Я бот для відстеження знижок.\n"
        "Надішли мені посилання на товар, щоб почати моніторинг.\n"
        "Команди:\n/list - список твоїх товарів\n/clear - очистити список"
    )


@dp.message(Command("list"))
async def cmd_list(message: types.Message):
    """Виводить список відстежуваних товарів користувача."""
    user_id = str(message.from_user.id)
    data = load_data()
    items = data.get(user_id, [])

    if not items:
        await message.answer("Ваш список відстеження порожній.")
        return

    text = "📋 **Ваші товари:**\n\n"
    for idx, item in enumerate(items, 1):
        text += f"{idx}. [{item['name']}]({item['url']}) — **{item['last_price']} грн**\n"
    await message.answer(text, parse_mode="Markdown", disable_web_page_preview=True)


@dp.message(Command("clear"))
async def cmd_clear(message: types.Message):
    """Очищує список товарів користувача."""
    user_id = str(message.from_user.id)
    data = load_data()
    if user_id in data:
        del data[user_id]
        save_data(data)
    await message.answer("Список товарів очищено.")


@dp.message()
async def handle_url(message: types.Message):
    """Обробляє нове посилання, парсить початкову ціну та зберігає у конфіг."""
    url = message.text.strip()
    if not url.startswith(("http://", "https://")):
        await message.answer("⚠️ Будь ласка, надішліть коректне посилання (починається з http/https).")
        return

    status_msg = await message.answer("⏳ Перевіряю сторінку товару...")
    title, price = await fetch_product_info(url)

    if not title or price is None:
        await status_msg.edit_text("❌ Не вдалося отримати ціну. Перевірте посилання або спробуйте інший магазин.")
        return

    user_id = str(message.from_user.id)
    data = load_data()
    data.setdefault(user_id, []).append({
        "url": url,
        "name": title,
        "last_price": price
    })
    save_data(data)

    await status_msg.edit_text(f"✅ Товар додано!\n**{title}**\nПоточна ціна: **{price} грн**", parse_mode="Markdown")


async def check_prices_job():
    """Фонове завдання: перевіряє ціни всіх товарів та сповіщає про зниження."""
    data = load_data()
    updated = False

    for user_id, items in data.items():
        for item in items:
            _, current_price = await fetch_product_info(item["url"])
            if current_price is None:
                continue

            old_price = item["last_price"]
            if current_price < old_price:
                diff = round(old_price - current_price, 2)
                try:
                    await bot.send_message(
                        chat_id=int(user_id),
                        text=(
                            f"🔥 **Ціна знизилась!**\n\n"
                            f"Товар: [{item['name']}]({item['url']})\n"
                            f"Стара ціна: {old_price} грн\n"
                            f"Нова ціна: **{current_price} грн** (-{diff} грн)"
                        ),
                        parse_mode="Markdown"
                    )
                except Exception as e:
                    logging.error(f"Помилка відправки повідомлення {user_id}: {e}")

            if current_price != old_price:
                item["last_price"] = current_price
                updated = True

    if updated:
        save_data(data)


async def main():
    scheduler = AsyncIOScheduler()
    # Перевірка цін кожні 30 хвилин (для тесту можна поставити seconds=30)
    scheduler.add_job(check_prices_job, "interval", minutes=30)
    scheduler.start()

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
