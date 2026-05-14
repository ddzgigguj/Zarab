"""
Основная логика управления ботом.
Связывает Telegram парсер и браузерный бот.
Управляет жизненным циклом ставок на матчи.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Optional

from telegram_parser import TelegramParser, Signal
from browser_bot import BrowserBot
from config import MAX_SKIP_ROUND

logger = logging.getLogger(__name__)


@dataclass
class ActiveMatch:
    """Активный матч на который ставим"""
    signal: Signal
    bets_placed: int = 0  # сколько ставок уже сделано
    rounds_seen: int = 0  # сколько раундов видели в Telegram
    missed_rounds: list = field(default_factory=list)  # пропущенные раунды
    is_cancelled: bool = False  # отменён ли матч
    match_opened: bool = False  # открыт ли матч в браузере


class Controller:
    def __init__(self):
        self.telegram = TelegramParser()
        self.browser = BrowserBot()
        self.active_matches: dict[int, ActiveMatch] = {}  # message_id -> ActiveMatch
        self._lock = asyncio.Lock()  # для безопасного доступа к браузеру

    async def start(self):
        """Запуск всех компонентов"""
        logger.info("=" * 50)
        logger.info("ЗАПУСК БОТА АВТОМАТИЧЕСКИХ СТАВОК")
        logger.info("=" * 50)

        # Запускаем браузер
        await self.browser.start()
        logger.info("Браузер готов")

        # Устанавливаем колбэки
        self.telegram.on_new_signal = self._on_new_signal
        self.telegram.on_round_completed = self._on_round_completed
        self.telegram.on_match_finished = self._on_match_finished

        # Запускаем Telegram
        await self.telegram.start()
        logger.info("Telegram парсер готов")
        logger.info("Бот запущен и ожидает сигналы...")
        logger.info("=" * 50)

    async def run(self):
        """Основной цикл работы"""
        await self.start()
        await self.telegram.client.run_until_disconnected()

    async def _on_new_signal(self, signal: Signal):
        """
        Обработка нового сигнала.
        1. Создаём ActiveMatch
        2. Находим матч в браузере
        3. Ставим на 1-й раунд
        """
        logger.info(f"\n{'─' * 40}")
        logger.info(f"НОВЫЙ СИГНАЛ: {signal.fighter1} vs {signal.fighter2}")
        logger.info(f"Тип ставки: {signal.bet_type}")
        logger.info(f"Лига: {signal.league}")
        logger.info(f"{'─' * 40}")

        # Создаём запись активного матча
        match = ActiveMatch(signal=signal)
        self.active_matches[signal.message_id] = match

        # Открываем матч в браузере и ставим на 1-й раунд
        async with self._lock:
            success = await self._open_match_and_bet(match)
            if success:
                match.match_opened = True
                match.bets_placed = 1
                logger.info(f"Ставка на раунд 1 сделана!")
            else:
                logger.error(f"Не удалось поставить на раунд 1")
                # Не отменяем — попробуем на следующих раундах

    async def _on_round_completed(self, signal: Signal, round_number: int):
        """
        Обработка завершения раунда.
        1. Проверяем не отменён ли матч
        2. Проверяем пропуски
        3. Ставим на следующий раунд
        """
        msg_id = signal.message_id
        if msg_id not in self.active_matches:
            return

        match = self.active_matches[msg_id]

        if match.is_cancelled:
            return

        logger.info(f"\n  Раунд {round_number} завершён: {signal.fighter1} vs {signal.fighter2}")

        match.rounds_seen = round_number

        # Проверяем — нужно ли ставить на следующий раунд
        next_round = round_number + 1
        expected_bets = round_number  # к этому моменту должно быть столько ставок

        # Считаем пропущенные раунды
        missed_count = expected_bets - match.bets_placed
        if missed_count > 0:
            # Были пропуски
            for r in range(match.bets_placed + 1, expected_bets + 1):
                if r not in match.missed_rounds:
                    match.missed_rounds.append(r)
                    logger.warning(f"  Пропущен раунд {r}!")

            # Проверяем правило: пропуск после 2-го раунда = отмена
            latest_miss = max(match.missed_rounds) if match.missed_rounds else 0
            if latest_miss > MAX_SKIP_ROUND:
                match.is_cancelled = True
                logger.warning(
                    f"  МАТЧ ОТМЕНЁН: пропуск в раунде {latest_miss} (после {MAX_SKIP_ROUND})"
                )
                # Возвращаемся на главную
                async with self._lock:
                    await self.browser.go_back_to_main()
                return

        # Ставим на следующий раунд
        async with self._lock:
            success = await self._place_next_bet(match)
            if success:
                match.bets_placed += 1
                logger.info(f"  Ставка на раунд {next_round} сделана! (всего: {match.bets_placed})")
            else:
                logger.error(f"  Не удалось поставить на раунд {next_round}")
                match.missed_rounds.append(next_round)

                # Проверяем правило пропуска
                if next_round > MAX_SKIP_ROUND:
                    match.is_cancelled = True
                    logger.warning(f"  МАТЧ ОТМЕНЁН: не смогли поставить после раунда {MAX_SKIP_ROUND}")
                    await self.browser.go_back_to_main()

    async def _on_match_finished(self, signal: Signal):
        """Обработка завершения матча"""
        msg_id = signal.message_id
        if msg_id in self.active_matches:
            match = self.active_matches[msg_id]
            logger.info(f"\n{'═' * 40}")
            logger.info(f"МАТЧ ЗАВЕРШЁН: {signal.fighter1} vs {signal.fighter2}")
            logger.info(f"Ставок сделано: {match.bets_placed}")
            logger.info(f"Раундов было: {signal.rounds_completed}")
            logger.info(f"Пропущено: {len(match.missed_rounds)}")
            logger.info(f"{'═' * 40}\n")
            del self.active_matches[msg_id]

        # Возвращаемся на главную для следующего матча
        async with self._lock:
            await self.browser.go_back_to_main()

    async def _open_match_and_bet(self, match: ActiveMatch) -> bool:
        """Открывает матч в браузере и делает первую ставку"""
        signal = match.signal

        # Переходим на главную MKX если нужно
        if not await self.browser.is_match_page() or \
           self.browser.current_fighters != (signal.fighter1, signal.fighter2):
            
            # Сначала на главную
            await self.browser.navigate_to_mkx()
            await asyncio.sleep(1)

            # Ищем и открываем матч
            found = await self.browser.find_and_open_match(signal.fighter1, signal.fighter2)
            if not found:
                logger.error(f"Матч не найден: {signal.fighter1} vs {signal.fighter2}")
                return False

        # Делаем ставку
        return await self.browser.place_bet(signal.bet_type)

    async def _place_next_bet(self, match: ActiveMatch) -> bool:
        """Делает ставку на следующий раунд"""
        signal = match.signal

        # Проверяем что мы на нужной странице матча
        if not match.match_opened or \
           self.browser.current_fighters != (signal.fighter1, signal.fighter2):
            # Нужно заново открыть матч
            await self.browser.navigate_to_mkx()
            await asyncio.sleep(0.5)
            found = await self.browser.find_and_open_match(signal.fighter1, signal.fighter2)
            if not found:
                return False
            match.match_opened = True

        # Ставим
        return await self.browser.place_bet(signal.bet_type)

    def get_status(self) -> str:
        """Возвращает текущий статус бота"""
        status_lines = [
            "=== СТАТУС БОТА ===",
            f"Активных матчей: {len(self.active_matches)}",
        ]
        for msg_id, match in self.active_matches.items():
            s = match.signal
            status_lines.append(
                f"  {s.fighter1} vs {s.fighter2} | "
                f"Тип: {s.bet_type} | "
                f"Ставок: {match.bets_placed} | "
                f"Раундов: {match.rounds_seen} | "
                f"Отменён: {match.is_cancelled}"
            )
        return "\n".join(status_lines)
