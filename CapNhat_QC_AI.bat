@echo off
cd /d "%~dp0"
title Cap Nhat QC AI - CPC1HN
color 0a

echo =======================================================
echo     CAP NHAT PHIEN BAN MOI TU GITHUB (QC AI CPC1HN)
echo =======================================================
echo.
python --version
if %errorlevel% neq 0 (
    echo [LOI] Khong tim thay Python! Vui long kiem tra lai cai dat Python.
    pause
    exit /b 1
)

python -m core.updater
if %errorlevel% neq 0 (
    echo.
    echo [THAT BAI] Qua trinh cap nhat gap loi. Vui long kiem tra thong bao o tren.
    pause
    exit /b 1
)

echo.
echo [THANH CONG] Hoan tat kiem tra/cap nhat QC AI CPC1HN!
pause
exit /b 0
