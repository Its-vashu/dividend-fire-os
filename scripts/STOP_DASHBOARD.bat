@echo off
setlocal enabledelayedexpansion
title Investment Dashboard - Stop
cd /d "%~dp0.."

set PORT=8001
set FOUND=0

echo.
echo Port %PORT% par dashboard dhoondh raha hoon...
echo.

for /f "tokens=5" %%P in ('netstat -ano ^| findstr ":%PORT% " ^| findstr "LISTENING"') do (
    set FOUND=1
    echo Mil gaya - Process ID %%P. Band kar raha hoon...
    taskkill /PID %%P /F >nul 2>&1
)

if "!FOUND!"=="0" (
    echo Port %PORT% par koi dashboard chal hi nahi raha - kuch karne ki zaroorat nahi.
) else (
    echo Dashboard band ho gaya.
)
echo.
pause
