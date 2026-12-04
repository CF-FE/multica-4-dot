@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Decision Service - win-work private tunnel
set "SSH=%SystemRoot%\System32\OpenSSH\ssh.exe"
set "CONFIG=%USERPROFILE%\.ssh\decision-tunnel.conf"
echo Decision Service MCP: http://127.0.0.1:18768/mcp
echo Health check:         http://127.0.0.1:18768/health
echo Keep this window open. Close it to stop the tunnel and retries.
echo SSH connection and forwarding logs are printed below.
if not exist "%SSH%" goto :missing
if not exist "%CONFIG%" goto :missing

:connect
powershell.exe -NoLogo -NoProfile -NonInteractive -Command "if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains 18768) { exit 1 }"
if errorlevel 1 goto :busy
echo.
echo [%date% %time%] Connecting to the configured private Decision Service host ...
"%SSH%" -F "%CONFIG%" -v -NT -o ExitOnForwardFailure=yes -o ConnectTimeout=8 -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -L 127.0.0.1:18768:127.0.0.1:8768 decision-private
set "SSH_RC=%errorlevel%"
echo [%date% %time%] SSH ended with exit code %SSH_RC%. Reconnecting in 5 seconds.
timeout /t 5 /nobreak >nul
goto :connect

:busy
echo [%date% %time%] Could not reserve port 18768. Check for an existing tunnel window or listener.
pause
exit /b 1

:missing
echo [%date% %time%] Missing OpenSSH or the local SSH profile: %CONFIG%
pause
exit /b 1
