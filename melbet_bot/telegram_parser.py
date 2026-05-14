"""
Парсер сигналов из Telegram группы.
Обрабатывает новые сообщения (сигналы) и редактирования (раунды).
"""

import re
import logging
from dataclasses import dataclass, field
from typing import Optional, Callable, Awaitable

from telethon import TelegramClient, events
from config import (
    TELEGRAM_API_ID,
    TELEGRAM_API_HASH,
    TELEGRAM_SESSION_NAME,
    TELEGRAM_GROUP,
    BET_TYPES,
)

logger = logging.getLogger(__name__)


@dataclass
class Signal:
    """Распознанный сигнал из Telegram"""
    message_id: int
    time: str  # "00:40 15-05-2026"
    league: str  # "#L1", "#L2", "#L3", "#L4"
    pair_tag: str  # "#ДиВораГоро"
    fighter1: str  # "ДиВора"
    fighter2: str  # "Горо"
    bet_type: str  # "Fatality" или "Regular"
    bet_tag: str  # "#БД" или "#Б2"
    coefficients: dict = field(default_factory=dict)  # {"p1": 1.43, "p2": 2.915, "fatality": 3.66, "brutality": 3.456, "regular": 1.936}
    rounds_completed: int = 0
    is_finished: bool = False


class TelegramParser:
    def __init__(self):
        self.client = TelegramClient(
            TELEGRAM_SESSION_NAME,
            TELEGRAM_API_ID,
            TELEGRAM_API_HASH
        )
        self.active_signals: dict[int, Signal] = {}  # message_id -> Signal
        
        # Колбэки
        self.on_new_signal: Optional[Callable[[Signal], Awaitable[None]]] = None
        self.on_round_completed: Optional[Callable[[Signal, int], Awaitable[None]]] = None
        self.on_match_finished: Optional[Callable[[Signal], Awaitable[None]]] = None

    async def start(self):
        """Запуск клиента Telegram"""
        await self.client.start()
        logger.info("Telegram клиент запущен")
        
        # Регистрируем обработчики
        self.client.on(events.NewMessage(chats=TELEGRAM_GROUP))(self._handle_new_message)
        self.client.on(events.MessageEdited(chats=TELEGRAM_GROUP))(self._handle_edited_message)
        
        logger.info(f"Слушаем группу: {TELEGRAM_GROUP}")

    async def run(self):
        """Запуск бесконечного цикла"""
        await self.start()
        await self.client.run_until_disconnected()

    async def _handle_new_message(self, event):
        """Обработка нового сообщения (сигнала)"""
        text = event.message.text
        if not text:
            return

        signal = self._parse_signal(text, event.message.id)
        if signal:
            self.active_signals[event.message.id] = signal
            logger.info(
                f"Новый сигнал: {signal.fighter1} vs {signal.fighter2} | "
                f"Тип: {signal.bet_type} | Лига: {signal.league}"
            )
            if self.on_new_signal:
                await self.on_new_signal(signal)

    async def _handle_edited_message(self, event):
        """Обработка редактирования сообщения (обновление раундов)"""
        text = event.message.text
        msg_id = event.message.id

        if not text or msg_id not in self.active_signals:
            # Может быть сигнал который мы ещё не видели (бот запущен после сигнала)
            # Попробуем распарсить как новый + раунды
            signal = self._parse_signal(text, msg_id)
            if signal:
                rounds = self._parse_rounds(text)
                if rounds:
                    signal.rounds_completed = len(rounds)
                    self.active_signals[msg_id] = signal
                    logger.info(
                        f"Подхватили существующий сигнал: {signal.fighter1} vs {signal.fighter2} | "
                        f"Раундов завершено: {signal.rounds_completed}"
                    )
                    if self.on_new_signal:
                        await self.on_new_signal(signal)
                    if self.on_round_completed:
                        await self.on_round_completed(signal, signal.rounds_completed)
            return

        signal = self.active_signals[msg_id]

        # Проверяем завершение матча
        if "Итог:" in text:
            signal.is_finished = True
            logger.info(f"Матч завершён: {signal.fighter1} vs {signal.fighter2}")
            if self.on_match_finished:
                await self.on_match_finished(signal)
            del self.active_signals[msg_id]
            return

        # Парсим раунды
        rounds = self._parse_rounds(text)
        if rounds:
            new_round_count = len(rounds)
            if new_round_count > signal.rounds_completed:
                signal.rounds_completed = new_round_count
                logger.info(
                    f"Раунд {new_round_count} завершён: {signal.fighter1} vs {signal.fighter2} | "
                    f"Результат: {rounds[-1]}"
                )
                if self.on_round_completed:
                    await self.on_round_completed(signal, new_round_count)

    def _parse_signal(self, text: str, message_id: int) -> Optional[Signal]:
        """
        Парсит текст сигнала и возвращает объект Signal.
        
        Пример входных данных:
        00:40 15-05-2026   #L1
        #ДиВораГоро
         БД 1% на каждый раунд #БД
        #ДиВора - #Горо
        p1/p2 - 1.43  |  2.915
        fbr -  3.66 | 3.456 | 1.936
        """
        lines = text.strip().split('\n')
        if len(lines) < 4:
            return None

        # Строка 1: время и лига
        time_league_match = re.match(
            r'(\d{1,2}:\d{2}\s+\d{2}-\d{2}-\d{4})\s+(#L\d+)',
            lines[0].strip()
        )
        if not time_league_match:
            return None

        time_str = time_league_match.group(1)
        league = time_league_match.group(2)

        # Строка 2: тег пары
        pair_tag = lines[1].strip()
        if not pair_tag.startswith('#'):
            return None

        # Строка 3: тип ставки
        bet_type = None
        bet_tag = None
        bet_line = lines[2].strip()
        
        for key, value in BET_TYPES.items():
            if key in bet_line:
                bet_type = value
                break

        # Определяем тег ставки (#БД или #Б2)
        bet_tag_match = re.search(r'(#БД|#Б\d+)', bet_line)
        if bet_tag_match:
            bet_tag = bet_tag_match.group(1)

        if not bet_type:
            return None

        # Строка 4: пара бойцов
        fighters_match = re.match(r'#(\S+)\s*-\s*#(\S+)', lines[3].strip())
        if not fighters_match:
            return None

        fighter1 = fighters_match.group(1)
        fighter2 = fighters_match.group(2)

        # Коэффициенты (опционально)
        coefficients = {}
        for line in lines[4:]:
            line = line.strip()
            # p1/p2
            p_match = re.match(r'p1/p2\s*-\s*([\d.]+)\s*\|\s*([\d.]+)', line)
            if p_match:
                coefficients['p1'] = float(p_match.group(1))
                coefficients['p2'] = float(p_match.group(2))
            # fbr (fatality | brutality | regular)
            fbr_match = re.match(r'fbr\s*-\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)', line)
            if fbr_match:
                coefficients['fatality'] = float(fbr_match.group(1))
                coefficients['brutality'] = float(fbr_match.group(2))
                coefficients['regular'] = float(fbr_match.group(3))

        return Signal(
            message_id=message_id,
            time=time_str,
            league=league,
            pair_tag=pair_tag,
            fighter1=fighter1,
            fighter2=fighter2,
            bet_type=bet_type,
            bet_tag=bet_tag or "",
            coefficients=coefficients,
        )

    def _parse_rounds(self, text: str) -> list[str]:
        """
        Парсит результаты раундов из текста.
        
        Пример:
        1. P1--R
        2. P2--F
        3. P1--B
        
        Возвращает: ["P1--R", "P2--F", "P1--B"]
        """
        rounds = []
        pattern = re.compile(r'^\d+\.\s*(P[12]--[RFB])', re.MULTILINE)
        matches = pattern.findall(text)
        return matches


# Для тестирования парсера отдельно
if __name__ == "__main__":
    parser = TelegramParser()

    # Тест парсинга сигнала
    test_signal_text = """00:40 15-05-2026   #L1
#ДиВораГоро
 БД 1% на каждый раунд #БД
#ДиВора - #Горо
p1/p2 - 1.43  |  2.915
fbr -  3.66 | 3.456 | 1.936"""

    signal = parser._parse_signal(test_signal_text, 1)
    if signal:
        print(f"Fighter1: {signal.fighter1}")
        print(f"Fighter2: {signal.fighter2}")
        print(f"Bet type: {signal.bet_type}")
        print(f"League: {signal.league}")
        print(f"Coefficients: {signal.coefficients}")
    else:
        print("Signal not parsed!")

    # Тест парсинга раундов
    test_rounds_text = """3:2
1. P1--B
2. P2--R
3. P1--F
4. P2--R
5. P1--B"""

    rounds = parser._parse_rounds(test_rounds_text)
    print(f"\nRounds: {rounds}")
    print(f"Count: {len(rounds)}")
