@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Decision Service - win-work private tunnel
set "TUNNEL_SCRIPT=%~f0"
set "TUNNEL_SSH=%ProgramFiles%\Git\usr\bin\ssh.exe"
set "TUNNEL_CONFIG=%USERPROFILE%\.ssh\decision-tunnel.conf"
if not exist "%TUNNEL_SSH%" exit /b 2
if not exist "%TUNNEL_CONFIG%" exit /b 2
powershell.exe -NoLogo -NoProfile -NonInteractive -Command "$source=[IO.File]::ReadAllText($env:TUNNEL_SCRIPT); $source=$source.Substring($source.IndexOf([char]10+'using System;')+1); Add-Type -TypeDefinition $source; exit [DecisionTunnel]::Run($env:TUNNEL_SSH,$env:TUNNEL_CONFIG)"
exit /b %errorlevel%

using System;
using System.Diagnostics;
using System.Net;
using System.Net.NetworkInformation;
using System.Threading;
using System.Threading.Tasks;

public static class DecisionTunnel
{
    const int Port = 18768;
    static readonly AutoResetEvent logReady = new AutoResetEvent(false);
    static string latestMessage;

    // A selected or blocked console may delay a message, never SSH supervision.
    static void PrintMessages()
    {
        for (;;)
        {
            logReady.WaitOne();
            string line = Interlocked.Exchange(ref latestMessage, null);
            if (line != null)
            {
                try { Console.WriteLine(line); }
                catch (System.IO.IOException) { return; }
            }
        }
    }

    static bool Listening()
    {
        foreach (var ep in IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners())
            if (ep.Port == Port && ep.Address.Equals(IPAddress.Loopback)) return true;
        return false;
    }

    static bool Healthy()
    {
        var request = WebRequest.CreateHttp("http://127.0.0.1:" + Port + "/health");
        request.Proxy = null;
        request.AllowAutoRedirect = false;
        request.KeepAlive = false;
        request.Timeout = request.ReadWriteTimeout = 3000;
        try
        {
            using (var response = (HttpWebResponse)request.GetResponse())
                return response.StatusCode == HttpStatusCode.OK;
        }
        catch (WebException error)
        {
            if (error.Response != null) error.Response.Close();
            return false; // The SSH listener can be ready before its upstream.
        }
    }

    public static int Run(string ssh, string config)
    {
        bool owner;
        using (var single = new Mutex(true, @"Local\DecisionServiceTunnel-" + Port, out owner))
        {
            if (!owner || Listening()) return 3;
            var logger = new Thread(PrintMessages);
            logger.IsBackground = true;
            logger.Start();
            bool connectedBefore = false;
            var info = new ProcessStartInfo(ssh, "-F \"" + config + "\" -nNT -q"
                + " -o BatchMode=yes -o ExitOnForwardFailure=yes -o ConnectTimeout=8"
                + " -o ServerAliveInterval=15 -o ServerAliveCountMax=3"
                + " -L 127.0.0.1:" + Port + ":127.0.0.1:8768 decision-private");
            info.UseShellExecute = false;
            info.RedirectStandardError = true;
            for (;;)
            {
                if (!Listening())
                {
                    using (var child = Process.Start(info))
                    {
                        child.BeginErrorReadLine(); // Discard SSH diagnostics without waiting on the pipe.
                        bool listening = false, announced = false;
                        Task<bool> probe = null;
                        long nextProbe = 0;
                        var startup = Stopwatch.StartNew();
                        try
                        {
                            // Wait on the process handle, never on EOF from a log pipe.
                            while (!child.WaitForExit(500))
                            {
                                if (!Listening())
                                {
                                    if (listening || startup.Elapsed.TotalSeconds >= 20) break;
                                    continue;
                                }
                                listening = true;
                                if (announced) continue;

                                // Probe off the supervision thread until the upstream is healthy.
                                if (probe == null && startup.ElapsedMilliseconds >= nextProbe)
                                {
                                    probe = Task.Factory.StartNew<bool>(Healthy);
                                    nextProbe = startup.ElapsedMilliseconds + 5000;
                                }
                                if (probe == null || !probe.IsCompleted) continue;
                                if (probe.Result && !child.HasExited)
                                {
                                    Interlocked.Exchange(ref latestMessage,
                                        DateTime.Now.ToString("[yyyy-MM-dd HH:mm:ss]") +
                                        (connectedBefore ? " Reconnected." : " Connected.") +
                                        " Decision Service 127.0.0.1:" + Port + " /health OK");
                                    logReady.Set();
                                    connectedBefore = announced = true;
                                }
                                probe = null;
                            }
                        }
                        finally
                        {
                            if (!child.HasExited)
                            {
                                try { child.Kill(); }
                                catch (InvalidOperationException) { if (!child.HasExited) throw; }
                                child.WaitForExit(5000);
                            }
                        }
                    }
                }
                Thread.Sleep(5000);
            }
        }
    }
}
