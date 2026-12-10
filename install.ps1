# MyPC Monitor - one-command install / uninstall.
#
#   powershell -ExecutionPolicy Bypass -File install.ps1             # install
#   powershell -ExecutionPolicy Bypass -File install.ps1 -Uninstall  # remove scheduled tasks
#
# Install: installs the Python dependencies, offers to download and configure
# LibreHardwareMonitor (sensors), registers the scheduled tasks
# (collector, overlay, LibreHardwareMonitor) and creates the desktop and Start
# menu shortcuts. Uninstall removes the scheduled tasks; your data folder
# (%LOCALAPPDATA%\mypc-monitor by default) is kept.
# Registering tasks needs administrator rights: the script relaunches itself
# elevated when needed.

param([switch]$Uninstall)

$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent $MyInvocation.MyCommand.Path

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    $argumentos = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$($MyInvocation.MyCommand.Path)`"")
    if ($Uninstall) { $argumentos += "-Uninstall" }
    Start-Process powershell -Verb RunAs -ArgumentList $argumentos -Wait
    exit
}

$python = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $python) {
    Write-Host "Python 3.12+ was not found in PATH. Install it from https://www.python.org/ and try again."
    Read-Host "Press Enter to close"
    exit 1
}

Set-Location $raiz
if ($Uninstall) {
    & $python monitor.py desinstalar
} else {
    & $python -m pip install --disable-pip-version-check -r requirements.txt
    Write-Host ""
    Write-Host "Temperatures, clocks, power and fans come from LibreHardwareMonitor (free, MPL-2.0)."
    Write-Host "It loads a low-level driver to read the sensors; some antivirus tools flag such drivers."
    $resposta = Read-Host "Download and configure LibreHardwareMonitor $([char]0x2014) recommended [Y/n]"
    if ($resposta -notmatch '^(n|no|nao)$') {
        & $python monitor.py instalar-lhm
    } else {
        Write-Host "Skipped: everything else works; sensor fields stay empty."
    }
    & $python monitor.py setup
    & $python ferramentas\criar_atalhos.py --raiz $raiz
    Write-Host ""
    Write-Host "Done. Open 'MyPC Monitor' from the Start menu, or run: python monitor.py interface"
}
Read-Host "Press Enter to close"
