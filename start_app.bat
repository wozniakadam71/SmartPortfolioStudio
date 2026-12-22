@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Smart Portfolio Studio

echo ==================================================
echo   Smart Portfolio Studio - uruchamianie...
echo ==================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Nie znaleziono srodowiska .venv - tworze je automatycznie...
    where py >nul 2>nul
    if %errorlevel%==0 (
        py -3 -m venv .venv
    ) else (
        where python >nul 2>nul
        if %errorlevel%==0 (
            python -m venv .venv
        ) else (
            echo [BLAD] Nie znaleziono Pythona w systemie.
            echo Zainstaluj Python 3.10+ ze strony https://www.python.org/downloads/
            echo podczas instalacji zaznacz opcje "Add Python to PATH".
            echo.
            pause
            exit /b 1
        )
    )
    if %errorlevel% neq 0 (
        echo [BLAD] Nie udalo sie utworzyc srodowiska wirtualnego .venv.
        pause
        exit /b 1
    )
)

if not exist ".venv\Scripts\streamlit.exe" (
    echo [2/3] Instaluje wymagane biblioteki z requirements.txt...
    echo       ^(moze to potrwac minute przy pierwszym uruchomieniu^)
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if %errorlevel% neq 0 (
        echo [BLAD] Instalacja bibliotek nie powiodla sie.
        pause
        exit /b 1
    )
)

echo [3/3] Uruchamiam Smart Portfolio Studio w przegladarce...
echo       Aby zatrzymac aplikacje, zamknij to okno lub nacisnij Ctrl+C.
echo.
".venv\Scripts\python.exe" -m streamlit run 0_Start.py
if %errorlevel% neq 0 (
    echo.
    echo [BLAD] Aplikacja zakonczyla sie bledem.
    pause
)
