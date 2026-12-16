# Builds MyPC-Monitor-Setup-<version>.exe
#
#   powershell -ExecutionPolicy Bypass -File empacotar\construir.ps1
#
# Needs: Python 3.12 with requirements.txt and pyinstaller, and Inno Setup 6
# (https://jrsoftware.org/isdl.php). Output goes to dist\ (ignored by git).
# LibreHardwareMonitor is downloaded from its official release and checked
# against the SHA256 pinned in mypc_monitor\lhm.py.

$ErrorActionPreference = "Stop"
$raiz = Split-Path -Parent $PSScriptRoot
$dist = Join-Path $raiz "dist"
$trabalho = Join-Path $raiz "build"

$iscc = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 (ISCC.exe) not found - https://jrsoftware.org/isdl.php" }

Push-Location $raiz
try {
    $versao = (python -c "from mypc_monitor.versao import VERSAO; print(VERSAO)").Trim()
    if ($LASTEXITCODE -ne 0 -or -not $versao) { throw "could not read the version" }
    Write-Host "MyPC Monitor $versao"

    python -m PyInstaller --noconfirm --clean --log-level WARN `
        --distpath $dist --workpath $trabalho empacotar\mypc-monitor.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

    # LHM: download + SHA256 check + extract + configure (port 8085, minimized),
    # with the same code the program uses.
    $lhm = Join-Path $trabalho "LibreHardwareMonitor"
    if (Test-Path $lhm) { Remove-Item -Recurse -Force $lhm }
    python -c "import sys; from mypc_monitor import lhm; lhm.instalar(destino=sys.argv[1])" $lhm
    if ($LASTEXITCODE -ne 0) { throw "LibreHardwareMonitor download or check failed" }

    & $iscc /Qp "/DVersao=$versao" "/DPrograma=$dist\MyPC Monitor" "/DLhm=$lhm" "/DSaida=$dist" empacotar\instalador.iss
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }

    $setup = Join-Path $dist "MyPC-Monitor-Setup-$versao.exe"
    $hash = (Get-FileHash $setup -Algorithm SHA256).Hash.ToLower()
    [IO.File]::WriteAllText("$setup.sha256", "$hash  MyPC-Monitor-Setup-$versao.exe`n")
    Write-Host "OK: $setup"
    Write-Host "SHA256: $hash"
} finally {
    Pop-Location
}
