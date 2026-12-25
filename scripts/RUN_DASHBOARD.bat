@echo off
title Investment Dashboard
color 0A
REM Repo root (this .bat lives in scripts\) so app + engine paths resolve.
cd /d "%~dp0.."

set PORT=8001
set URL=http://127.0.0.1:%PORT%/portfolio

echo.
echo ====================================================================
echo     INVESTMENT DASHBOARD
echo ====================================================================
echo.

REM --- Already running? Don't start a second copy - just open the page. ---
powershell -NoProfile -Command "try { $c = New-Object System.Net.Sockets.TcpClient; $c.Connect('127.0.0.1', %PORT%); $c.Close(); exit 0 } catch { exit 1 }" >nul 2>&1
if not errorlevel 1 (
    echo Dashboard pehle se chal raha hai ^(port %PORT% busy hai^).
    echo Naya server nahi khol raha - seedha browser khol raha hoon.
    echo.
    start "" "%URL%"
    echo Agar browser khud nahi khula to yeh link copy-paste kar lena:
    echo     %URL%
    echo.
    pause
    exit /b 0
)

REM --- Not running yet: start it, and open the browser once it's genuinely ready. ---
echo Server start ho raha hai, thoda ruko...
echo Server ready hote hi browser apne aap khul jayega.
echo.
start "" /min powershell -NoProfile -WindowStyle Hidden -Command ^
  "for ($i=0; $i -lt 40; $i++) { try { $c = New-Object System.Net.Sockets.TcpClient; $c.Connect('127.0.0.1', %PORT%); $c.Close(); Start-Sleep -Seconds 1; Start-Process '%URL%'; exit } catch { Start-Sleep -Seconds 1 } }"

echo --------------------------------------------------------------------
echo Server ke logs/errors NEECHE isi window mein dikhenge - ise band mat karna.
echo Band karne ke liye: is window mein Ctrl+C dabao, YA scripts\STOP_DASHBOARD.bat chalao.
echo --------------------------------------------------------------------
echo.
python -m uvicorn app.main:app --host 0.0.0.0 --port %PORT% --reload
echo.
echo Server ruk gaya.
pause
