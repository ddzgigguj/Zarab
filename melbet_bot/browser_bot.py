"""
Браузерный бот для автоматических ставок на Мелбет.
Использует Playwright для управления браузером Chrome.
Находит матч по паре бойцов и кликает на нужный тип ставки.
"""

import asyncio
import logging
from typing import Optional

from playwright.async_api import async_playwright, Browser, BrowserContext, Page

from config import (
    MELBET_MKX_URL,
    PAGE_TIMEOUT,
    CLICK_DELAY,
    SITE_BUTTON_TEXT,
)

logger = logging.getLogger(__name__)


class BrowserBot:
    def __init__(self):
        self.playwright = None
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self.current_match_page: Optional[Page] = None
        self.is_on_match: bool = False
        self.current_fighters: tuple[str, str] = ("", "")

    async def start(self):
        """
        Запускает браузер и подключается к уже открытому Chrome.
        Chrome должен быть запущен с флагом --remote-debugging-port=9222
        """
        self.playwright = await async_playwright().start()
        
        try:
            # Подключаемся к уже запущенному браузеру
            self.browser = await self.playwright.chromium.connect_over_cdp(
                "http://localhost:9222"
            )
            logger.info("Подключились к существующему браузеру Chrome")
            
            # Берём первый контекст (уже авторизованный)
            contexts = self.browser.contexts
            if contexts:
                self.context = contexts[0]
                pages = self.context.pages
                if pages:
                    self.page = pages[0]
                    logger.info(f"Используем открытую страницу: {self.page.url}")
                else:
                    self.page = await self.context.new_page()
            else:
                self.context = await self.browser.new_context()
                self.page = await self.context.new_page()

        except Exception as e:
            logger.error(f"Не удалось подключиться к Chrome: {e}")
            logger.info("Запускаем новый браузер...")
            self.browser = await self.playwright.chromium.launch(
                headless=False,
                args=['--start-maximized']
            )
            self.context = await self.browser.new_context(
                viewport={'width': 1920, 'height': 1080}
            )
            self.page = await self.context.new_page()

    async def stop(self):
        """Остановка браузера"""
        if self.playwright:
            await self.playwright.stop()
            logger.info("Браузер остановлен")

    async def navigate_to_mkx(self):
        """Переход на главную страницу Mortal Kombat X"""
        try:
            await self.page.goto(MELBET_MKX_URL, wait_until="domcontentloaded")
            await self.page.wait_for_timeout(2000)
            logger.info("Перешли на страницу Mortal Kombat X")
            self.is_on_match = False
            return True
        except Exception as e:
            logger.error(f"Ошибка навигации на MKX: {e}")
            return False

    async def find_and_open_match(self, fighter1: str, fighter2: str) -> bool:
        """
        Ищет матч по именам бойцов на главной странице MKX и открывает его.
        Ищет по тексту на странице — имена бойцов в левом списке.
        """
        self.current_fighters = (fighter1, fighter2)
        logger.info(f"Ищем матч: {fighter1} vs {fighter2}")

        try:
            # Убеждаемся что мы на странице MKX
            if "mortal-kombat" not in self.page.url:
                await self.navigate_to_mkx()

            await self.page.wait_for_timeout(1000)

            # Стратегия поиска: ищем ссылку на матч по именам бойцов
            # На сайте пары отображаются как "Боец1 \n Боец2" в левой панели
            
            # Пробуем найти по первому бойцу
            match_found = await self._try_find_match_link(fighter1, fighter2)
            
            if match_found:
                self.is_on_match = True
                logger.info(f"Матч открыт: {fighter1} vs {fighter2}")
                return True
            else:
                logger.warning(f"Матч не найден: {fighter1} vs {fighter2}")
                return False

        except Exception as e:
            logger.error(f"Ошибка при поиске матча: {e}")
            return False

    async def _try_find_match_link(self, fighter1: str, fighter2: str) -> bool:
        """Пытается найти и кликнуть на ссылку матча"""
        try:
            # Ищем элементы содержащие имена бойцов в левой панели
            # Формат на сайте: имена через перенос строки в одном блоке
            
            # Способ 1: ищем по тексту первого бойца
            elements = await self.page.query_selector_all(
                f'text="{fighter1}"'
            )
            
            for element in elements:
                # Проверяем что рядом есть второй боец
                parent = await element.evaluate_handle('el => el.closest("a") || el.closest("[class*=game]") || el.closest("[class*=match]") || el.parentElement.parentElement')
                parent_text = await parent.inner_text() if parent else ""
                
                if fighter2.lower() in parent_text.lower():
                    await element.click()
                    await self.page.wait_for_timeout(2000)
                    return True

            # Способ 2: ищем через XPath по обоим именам
            # Ищем любой элемент содержащий оба имени
            locator = self.page.locator(f'//*[contains(text(), "{fighter1}")]')
            count = await locator.count()
            
            for i in range(count):
                el = locator.nth(i)
                try:
                    # Получаем родительский блок
                    parent = el.locator("xpath=ancestor::a[1]")
                    if await parent.count() > 0:
                        parent_text = await parent.inner_text()
                        if fighter2 in parent_text:
                            await parent.click()
                            await self.page.wait_for_timeout(2000)
                            return True
                except:
                    continue

            # Способ 3: ищем в левом сайдбаре по классам 1xbet/melbet
            sidebar_items = await self.page.query_selector_all(
                '.c-events__item, .c-events-scoreboard, [class*="event-item"], [class*="game-item"]'
            )
            
            for item in sidebar_items:
                item_text = await item.inner_text()
                if fighter1 in item_text and fighter2 in item_text:
                    await item.click()
                    await self.page.wait_for_timeout(2000)
                    return True

            # Способ 4: просто ищем текст обоих бойцов на всей странице
            page_content = await self.page.content()
            if fighter1 in page_content and fighter2 in page_content:
                # Попробуем кликнуть по первому найденному
                first_fighter_el = self.page.locator(f'text="{fighter1}"').first
                if await first_fighter_el.count() > 0:
                    await first_fighter_el.click()
                    await self.page.wait_for_timeout(2000)
                    
                    # Проверяем что перешли на страницу матча
                    new_content = await self.page.content()
                    if "Тип победы" in new_content or "Fatality" in new_content:
                        return True

            return False

        except Exception as e:
            logger.error(f"Ошибка поиска матча: {e}")
            return False

    async def place_bet(self, bet_type: str) -> bool:
        """
        Делает ставку на указанный тип.
        bet_type: "Fatality" или "Regular"
        
        Кликает на кнопку "Fatality в X раунде" или "Без добивания в X раунде"
        """
        button_text = SITE_BUTTON_TEXT.get(bet_type)
        if not button_text:
            logger.error(f"Неизвестный тип ставки: {bet_type}")
            return False

        logger.info(f"Ставим на: {button_text}")

        try:
            # Ищем кнопку с коэффициентом рядом с текстом типа ставки
            # На сайте: "Fatality в 8 раунде   [2.74]"
            # или "Без добивания в 8 раунде   [1.45]"

            # Способ 1: ищем строку содержащую нужный текст и кликаем на коэффициент
            bet_row = self.page.locator(f'//*[contains(text(), "{button_text}")]').first
            
            if await bet_row.count() > 0:
                # Ищем кнопку с коэффициентом в той же строке/родителе
                parent_row = bet_row.locator("xpath=ancestor::div[1]")
                
                # Кликаем на элемент с коэффициентом (обычно это span/button с числом)
                coeff_button = parent_row.locator(
                    'span[class*="coef"], span[class*="odd"], '
                    'button[class*="coef"], a[class*="coef"], '
                    '[class*="bet-pick"], [class*="coefficient"]'
                ).first
                
                if await coeff_button.count() > 0:
                    await coeff_button.click()
                    await self.page.wait_for_timeout(CLICK_DELAY)
                    logger.info(f"Ставка сделана: {button_text}")
                    return True

            # Способ 2: ищем по тексту "Fatality" или "Без добивания" + клик на коэффициент рядом
            all_market_rows = await self.page.query_selector_all(
                '.bets__item, .bet_group__item, [class*="market-row"], [class*="bet-row"], tr, .coupon-row'
            )
            
            for row in all_market_rows:
                row_text = await row.inner_text()
                if button_text.lower() in row_text.lower() and "раунде" in row_text.lower():
                    # Нашли нужную строку — кликаем на коэффициент
                    coeff_el = await row.query_selector(
                        '[class*="coef"], [class*="odd"], [class*="price"], span:last-child, .bet-pick'
                    )
                    if coeff_el:
                        await coeff_el.click()
                        await self.page.wait_for_timeout(CLICK_DELAY)
                        logger.info(f"Ставка сделана (способ 2): {button_text}")
                        return True
                    else:
                        # Просто кликаем на строку
                        await row.click()
                        await self.page.wait_for_timeout(CLICK_DELAY)
                        logger.info(f"Ставка сделана (клик по строке): {button_text}")
                        return True

            # Способ 3: прямой поиск кликабельного элемента по тексту
            clickable = self.page.get_by_text(
                f"{button_text}", exact=False
            ).first
            
            if await clickable.count() > 0:
                # Ищем ближайший кликабельный элемент с числом (коэффициент)
                parent = clickable.locator("xpath=..")
                # Получаем все элементы-соседи которые содержат число
                siblings = parent.locator('[class*="coef"], [class*="odd"], span')
                
                for i in range(await siblings.count()):
                    sib = siblings.nth(i)
                    text = await sib.inner_text()
                    # Проверяем что это число (коэффициент)
                    try:
                        float(text.strip())
                        await sib.click()
                        await self.page.wait_for_timeout(CLICK_DELAY)
                        logger.info(f"Ставка сделана (способ 3): {button_text} = {text.strip()}")
                        return True
                    except ValueError:
                        continue

            logger.error(f"Кнопка ставки не найдена: {button_text}")
            return False

        except Exception as e:
            logger.error(f"Ошибка при ставке: {e}")
            return False

    async def go_back_to_main(self):
        """Вернуться на главную страницу MKX (список матчей)"""
        try:
            await self.navigate_to_mkx()
            self.is_on_match = False
            self.current_fighters = ("", "")
        except Exception as e:
            logger.error(f"Ошибка возврата на главную: {e}")

    async def is_match_page(self) -> bool:
        """Проверяет что мы на странице конкретного матча"""
        try:
            content = await self.page.content()
            return "Тип победы" in content or "Fatality" in content
        except:
            return False

    async def wait_for_page_ready(self, timeout: int = 5000):
        """Ждёт загрузки страницы"""
        try:
            await self.page.wait_for_load_state("domcontentloaded", timeout=timeout)
        except:
            pass
