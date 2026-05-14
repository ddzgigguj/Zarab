@echo off
REM Запуск Chrome с remote debugging для подключения бота
REM Закрой ВСЕ окна Chrome перед запуском этого скрипта!

echo Запускаем Chrome с remote debugging на порту 9222...
echo.
echo ВАЖНО: Все окна Chrome должны быть закрыты перед запуском!
echo.

start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --user-data-dir="%USERPROFILE%\chrome-melbet-bot"

echo Chrome запущен. Теперь:
echo 1. Залогинься в Мелбет
echo 2. Открой страницу Mortal Kombat X
echo 3. Включи "Ставка в 1 клик"
echo 4. Запусти бота: python main.py
pause
