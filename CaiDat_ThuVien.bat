@echo off
cd /d "%~dp0"
title Cai Dat Thu Vien QC AI - CPC1HN
color 0b

echo =======================================================
echo     CHUONG TRINH CAI DAT THU VIEN TU DONG (QC AI)
echo =======================================================
echo.
echo Dang kiem tra phien ban Python...
python --version
if %errorlevel% neq 0 (
    echo.
    echo [LOI] May tinh nay chua cai dat Python! Vui long cai Python 3.14 (64-bit) truoc.
    echo.
    pause
    exit /b 1
)

if not exist "%~dp0requirements.txt" (
    echo.
    echo [LOI] Khong tim thay file requirements.txt trong thu muc ung dung!
    echo.
    pause
    exit /b 1
)

echo.
echo Dang tien hanh tai va cai dat cac thu vien theo requirements.txt...
echo Qua trinh nay co the mat 1-2 phut va can co ket noi mang.
echo.

python -m pip install --upgrade pip
python -m pip install -r "%~dp0requirements.txt"
if %errorlevel% neq 0 (
    echo.
    echo [LOI] Qua trinh cai dat thu vien gap su co (ma loi %errorlevel%).
    echo Vui long dong ung dung dang chay (neu co) va thu lai.
    echo.
    pause
    exit /b 1
)

echo.
echo =======================================================
echo   CAI DAT HOAN TAT!
echo   HE THONG DA SAN SANG DE CHAY.
echo   Ban co the dong cua so nay va mo file KhoiDong_QC_AI.bat.
echo =======================================================
pause
exit /b 0
