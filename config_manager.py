"""Модуль для управління файлом конфігурації та історією цін товарів."""

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


class ConfigManager:
    """Клас для зчитування, збереження конфігурації та порівняння цін у JSON-файлі."""

    def __init__(self, file_path: str = "config.json") -> None:
        """Ініціалізує менеджер конфігурації.

        Args:
            file_path: Шлях до JSON-файлу конфігурації.
        """
        self.file_path = Path(file_path)
        self._ensure_file_exists()

    def _ensure_file_exists(self) -> None:
        """Створює файл конфігурації зі стандартною структурою, якщо він відсутній."""
        if not self.file_path.exists():
            default_data = {"check_interval_minutes": 60, "users": {}}
            self.save_data(default_data)
            logger.info("Створено новий файл конфігурації: %s", self.file_path)

    def load_data(self) -> Dict[str, Any]:
        """Зчитує дані з файлу конфігурації.

        Обробляє нештатні ситуації: відсутність файлу або пошкоджений JSON.

        Returns:
            Словник із даними конфігурації.
        """
        try:
            with self.file_path.open("r", encoding="utf-8") as file:
                return json.load(file)
        except (json.JSONDecodeError, OSError) as exc:
            logger.error("Помилка читання конфігурації (%s). Відновлення структури.", exc)
            fallback_data = {"check_interval_minutes": 60, "users": {}}
            self.save_data(fallback_data)
            return fallback_data

    def save_data(self, data: Dict[str, Any]) -> None:
        """Зберігає словник даних у файл конфігурації.

        Args:
            data: Дані для запису у форматі JSON.
        """
        try:
            with self.file_path.open("w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False, indent=4)
        except OSError as exc:
            logger.critical("Не вдалося зберегти конфігурацію: %s", exc)

    def add_product(self, user_id: int, url: str, title: str, initial_price: float) -> bool:
        """Додає новий товар до списку відстеження користувача.

        Args:
            user_id: Ідентифікатор користувача Telegram.
            url: Посилання на сторінку товару.
            title: Назва товару.
            initial_price: Початкова зафіксована ціна.

        Returns:
            True, якщо товар додано; False, якщо таке посилання вже відстежується.
        """
        data = self.load_data()
        uid = str(user_id)
        data["users"].setdefault(uid, [])

        if any(item["url"] == url for item in data["users"][uid]):
            return False

        data["users"][uid].append({
            "url": url,
            "title": title,
            "last_price": initial_price
        })
        self.save_data(data)
        return True

    def remove_product(self, user_id: int, index: int) -> Optional[str]:
        """Видаляє товар зі списку користувача за порядковим номером.

        Args:
            user_id: Ідентифікатор користувача Telegram.
            index: Індекс товару в списку (починаючи з 0).

        Returns:
            Назву видаленого товару або None, якщо індекс некоректний.
        """
        data = self.load_data()
        uid = str(user_id)
        products = data["users"].get(uid, [])

        if 0 <= index < len(products):
            removed = products.pop(index)
            self.save_data(data)
            return removed["title"]
        return None

    def get_user_products(self, user_id: int) -> List[Dict[str, Any]]:
        """Повертає список товарів конкретного користувача."""
        data = self.load_data()
        return data["users"].get(str(user_id), [])

    def compare_and_update_price(
        self, user_id: int, url: str, new_price: float
    ) -> Optional[float]:
        """Порівнює нову ціну зі старою та оновлює її в конфігурації.

        Args:
            user_id: Ідентифікатор користувача Telegram.
            url: Посилання на товар.
            new_price: Актуальна ціна, отримана парсером.

        Returns:
            Попередню ціну, якщо нова ціна МЕНША за попередню (сигнал для сповіщення).
            None, якщо ціна не змінилася або зросла.
        """
        data = self.load_data()
        uid = str(user_id)
        products = data["users"].get(uid, [])

        for product in products:
            if product["url"] == url:
                old_price = float(product["last_price"])
                if new_price != old_price:
                    product["last_price"] = new_price
                    self.save_data(data)
                if new_price < old_price:
                    return old_price
                return None
        return None
