@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Decision Service - win-work private tunnel
set "SSH=%ProgramFiles%\Git\usr\bin\ssh.exe"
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
powershell.exe -NoLogo -NoProfile -NonInteractive -Command ^
  "function EventLine([string]$msg) { [Console]::WriteLine(('[{0:HH:mm:ss}] {1}' -f (Get-Date), $msg)) }" ^
  "$info = New-Object Diagnostics.ProcessStartInfo; $info.FileName = $env:SSH; $info.UseShellExecute = $false; $info.RedirectStandardError = $true;" ^
  "$info.Arguments = '-F ' + [char]34 + $env:CONFIG + [char]34 + ' -NT -o LogLevel=ERROR -o LogVerbose=*:*channel_post_port_listener*:*,*:*channel_setup_fwd_listener_tcpip*:* -o ExitOnForwardFailure=yes -o ConnectTimeout=8 -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -L 127.0.0.1:18768:127.0.0.1:8768 decision-private';" ^
  "$child = [Diagnostics.Process]::Start($info); try { while ($null -ne ($line = $child.StandardError.ReadLine())) {" ^
  "  if ($line -like '*Local forwarding listening on *') { EventLine 'Connected. Local MCP port is ready.' }" ^
  "  elseif ($line -like '*Connection to port * forwarding to * requested.') { EventLine 'New TCP connection forwarded.' }" ^
  "  elseif ($line -match '^(ssh:|bind |channel [0-9]+: open failed:)|permission denied|host key verification failed|remote host identification has changed|connection (refused|reset|closed|timed out)|not responding|broken pipe|bad configuration|cannot listen|could not request local forwarding|no such identity' ) { EventLine $line }" ^
  "}; $child.WaitForExit(); exit $child.ExitCode } finally { if (!$child.HasExited) { $child.Kill() }; $child.Dispose() }"
echo [%date% %time%] SSH session ended. Reconnecting in 5 seconds.
powershell.exe -NoLogo -NoProfile -NonInteractive -Command "Start-Sleep -Seconds 5"
goto :connect

:busy
echo [%date% %time%] Could not reserve port 18768. Check for an existing tunnel window or listener.
pause
exit /b 1

:missing
echo [%date% %time%] Missing Git for Windows OpenSSH or the local SSH profile: %CONFIG%
pause
exit /b 1
