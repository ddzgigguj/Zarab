@echo off
REM Запуск бота автоматических ставок
echo ========================================
echo   MELBET AUTO-BET BOT - Mortal Kombat X
echo ========================================
echo.

REM Проверяем что Python установлен
python --version >nul 2>&1
if errorlevel 1 (
    echo ОШИБКА: Python не найден! Установи Python 3.10+
    pause
    exit /b 1
)

echo Запускаем бота...
echo Для остановки нажми Ctrl+C
echo.

python main.py

pause
