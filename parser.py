"""Модуль для асинхронного отримання назви та ціни товару з вебсторінок."""

import logging
import re
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse

import aiohttp
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


@dataclass
class ProductInfo:
    """Структура даних із результатом парсингу товару."""
    title: str
    price: float


class PriceParser:
    """Асинхронний парсер сторінок інтернет-магазинів."""

    HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "uk-UA,uk;q=0.9,en;q=0.8",
    }

    DOMAIN_SELECTORS = {
        "rozetka.com.ua": {"title": "h1.product__title", "price": "p.product-price__big"},
        "books-toscrape.com": {"title": "div.product_main h1", "price": "p.price_color"},
    }

    @staticmethod
    def is_valid_url(url: str) -> bool:
        """Перевіряє коректність формату URL-посилання."""
        try:
            parsed = urlparse(url)
            return parsed.scheme in ("http", "https") and bool(parsed.netloc)
        except ValueError:
            return False

    @staticmethod
    def _clean_price(raw_price: str) -> Optional[float]:
        """Очищає рядок із ціною від символів валюти, пробілів і перетворює у float."""
        cleaned = re.sub(r"[^\d.,]", "", raw_price).replace(",", ".")
        if cleaned.count(".") > 1:
            parts = cleaned.split(".")
            cleaned = "".join(parts[:-1]) + "." + parts[-1]
        try:
            value = float(cleaned)
            return value if value > 0 else None
        except ValueError:
            return None

    async def fetch_product(self, url: str) -> Optional[ProductInfo]:
        """Завантажує HTML-сторінку та витягує назву і ціну товару.

        Args:
            url: Посилання на сторінку товару.

        Returns:
            Об'єкт ProductInfo або None у разі помилки мережі чи парсингу.
        """
        if not self.is_valid_url(url):
            logger.warning("Некоректний URL: %s", url)
            return None

        timeout = aiohttp.ClientTimeout(total=15)
        try:
            async with aiohttp.ClientSession(headers=self.HEADERS, timeout=timeout) as session:
                async with session.get(url) as response:
                    if response.status != 200:
                        logger.warning("Сайт %s повернув статус %d", url, response.status)
                        return None
                    html = await response.text()
        except (aiohttp.ClientError, TimeoutError) as exc:
            logger.error("Помилка мережі при запиті до %s: %s", url, exc)
            return None

        return self._parse_html(html, url)

    def _parse_html(self, html: str, url: str) -> Optional[ProductInfo]:
        """Витягує дані зі сторінки через мікророзмітку або CSS-селектори."""
        soup = BeautifulSoup(html, "html.parser")
        domain = urlparse(url).netloc.replace("www.", "")

        title_tag = soup.find("meta", property="og:title") or soup.find("h1")
        title = (
            title_tag.get("content", "").strip()
            if title_tag and title_tag.name == "meta"
            else (title_tag.get_text(strip=True) if title_tag else "Невідомий товар")
        )

        meta_price = (
            soup.find("meta", itemprop="price")
            or soup.find("meta", property="product:price:amount")
            or soup.find("meta", property="og:price:amount")
        )
        if meta_price and meta_price.get("content"):
            price = self._clean_price(meta_price["content"])
            if price:
                return ProductInfo(title=title[:80], price=price)

        for known_domain, selectors in self.DOMAIN_SELECTORS.items():
            if known_domain in domain:
                price_el = soup.select_one(selectors["price"])
                title_el = soup.select_one(selectors["title"])
                if price_el:
                    price = self._clean_price(price_el.get_text())
                    if price:
                        final_title = title_el.get_text(strip=True) if title_el else title
                        return ProductInfo(title=final_title[:80], price=price)

        logger.warning("Не вдалося знайти ціну на сторінці: %s", url)
        return None
