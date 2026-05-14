"""
MelBet Auto-Bet Bot
====================
Автоматические ставки на Mortal Kombat X в Мелбет
по сигналам из Telegram группы.

Запуск:
    python main.py

Перед запуском:
    1. Настрой config.py (Telegram API, группа)
    2. Запусти Chrome с remote debugging:
       chrome.exe --remote-debugging-port=9222
    3. Залогинься в Мелбет в этом Chrome
    4. Открой страницу Mortal Kombat X
    5. Включи "Ставка в 1 клик"
"""

import asyncio
import logging
import sys
import signal as os_signal
from datetime import datetime

from controller import Controller
from config import LOG_FILE, LOG_LEVEL


def setup_logging():
    """Настройка логирования в файл и консоль"""
    log_format = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    date_format = "%Y-%m-%d %H:%M:%S"

    # Уровень логирования
    level = getattr(logging, LOG_LEVEL.upper(), logging.INFO)

    # Логгер
    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    # Вывод в консоль
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(logging.Formatter(log_format, date_format))
    root_logger.addHandler(console_handler)

    # Вывод в файл
    file_handler = logging.FileHandler(LOG_FILE, encoding='utf-8')
    file_handler.setLevel(level)
    file_handler.setFormatter(logging.Formatter(log_format, date_format))
    root_logger.addHandler(file_handler)

    logging.info(f"Логирование настроено. Файл: {LOG_FILE}")


def print_banner():
    """Красивый баннер при запуске"""
    banner = """
╔══════════════════════════════════════════════════╗
║          MELBET AUTO-BET BOT v1.0                ║
║          Mortal Kombat X                         ║
║──────────────────────────────────────────────────║
║  Telegram → Сигнал → Браузер → Ставка           ║
╚══════════════════════════════════════════════════╝
    """
    print(banner)


async def main():
    """Главная функция запуска"""
    print_banner()
    setup_logging()

    logger = logging.getLogger(__name__)
    logger.info(f"Запуск бота: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    controller = Controller()

    # Обработка Ctrl+C для graceful shutdown
    loop = asyncio.get_event_loop()

    def shutdown_handler():
        logger.info("Получен сигнал остановки. Завершаем...")
        for task in asyncio.all_tasks(loop):
            task.cancel()

    # На Windows signal.SIGINT обрабатывается иначе
    if sys.platform != 'win32':
        loop.add_signal_handler(os_signal.SIGINT, shutdown_handler)
        loop.add_signal_handler(os_signal.SIGTERM, shutdown_handler)

    try:
        await controller.run()
    except KeyboardInterrupt:
        logger.info("Остановлено пользователем (Ctrl+C)")
    except asyncio.CancelledError:
        logger.info("Задачи отменены")
    except Exception as e:
        logger.error(f"Критическая ошибка: {e}", exc_info=True)
    finally:
        await controller.browser.stop()
        logger.info("Бот остановлен")


if __name__ == "__main__":
    # На Windows нужен специальный event loop policy для asyncio
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    asyncio.run(main())
