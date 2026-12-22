# MyPC Monitor

A Windows desktop monitor that answers two questions:

- **Now:** what is the machine doing? CPU and GPU load and temperature, memory, VRAM,
  and which programs are using them.
- **Later:** how long was the PC on each day, how much of that was real use, how the
  sensors behaved over weeks, and what is filling up the disks.

Free tools cover the real-time part well (HWiNFO64, MSI Afterburner). Usage sessions,
sensor history and disk-space history in one place are what this project adds.

A small collector runs 24/7 (a scheduled task, no console window) and writes to a local
SQLite database. A PyQt6 window reads it.

> The code, comments and UI are in Brazilian Portuguese. This README is in English.

![Live tab: CPU, GPU, memory and VRAM cards and the programs using them](docs/screenshots/ao-vivo.png)

## Download

**[Download the installer for Windows 10/11 (x64)](https://mypcmonitor.pages.dev/en/#download)**
— no Python or command line needed. The link opens the project website, which has the install steps and the
file checksum. Updating from an older version: [mypcmonitor.pages.dev/en/update/](https://mypcmonitor.pages.dev/en/update/).
Every version is also on the [releases page](https://github.com/SrCortez/mypc-monitor/releases).

- LibreHardwareMonitor 0.9.6 is included and configured. On its first run it may ask to
  install its sensor driver (PawnIO).
- The installer asks for administrator rights once, to create the scheduled tasks. It shows
  up in *Installed apps*, and uninstalling removes the tasks (your data stays in
  `%LOCALAPPDATA%\mypc-monitor`).
- **The installer is not code-signed**, so SmartScreen will say "Windows protected your PC".
  Click *More info* → *Run anyway*. Each release publishes the SHA-256 of the file.

| | |
| --- | --- |
| ![Hardware tab](docs/screenshots/hardware.png) | ![History tab](docs/screenshots/historico.png) |
| ![Sessions tab](docs/screenshots/sessoes.png) | ![Programs tab](docs/screenshots/programas.png) |
| ![Storage summary](docs/screenshots/armazenamento-resumo.png) | ![Space by file type](docs/screenshots/armazenamento-por-tipo.png) |

## Features

| Tab | What it shows |
| --- | --- |
| **Ao vivo** (Live) | CPU/GPU/memory/VRAM gauges and the top processes, refreshed every second |
| **Hardware** | Power draw, fans, disk and network throughput, per-process usage |
| **Histórico** (History) | Sensor curves from 6 hours to 30 days, with a reading cursor that shows *which processes* were consuming CPU, memory and GPU at that moment |
| **Sessões** (Sessions) | On / in use / asleep per day, rebuilt from the Windows Event Log, with how each session ended (shutdown, restart, crash) |
| **Programas** (Programs) | Usage time, CPU and network per program (foreground window + Windows SRUM) |
| **Armazenamento** (Storage) | Daily scan of every fixed disk: folder tree, largest files, cleanup suggestions, duplicates, low-space alert, and **space by file type** |

Plus an optional always-on-top hardware overlay, toggled from the window.

### Space by file type

The *Por tipo* sub-tab of **Armazenamento** shows, per disk or for all disks, how much
space goes to videos, music, images, **disk images (ISO, VHD)**, installers, archives,
documents and everything else — a stacked bar, a legend and a table. It reuses the daily
scan, counts every file (not only the large ones), ignores cloud-only placeholders and
counts each hardlinked file once.

Export it as a self-contained HTML page with the *Exportar HTML…* button, or from the
command line:

```powershell
python monitor.py tipos --html space-by-type.html
```

The program **never deletes anything**: cleanup rules only suggest, and double-clicking an
item opens it in Explorer.

## Requirements

- Windows 11 (Windows 10 works with a fallback for per-process counters)
- Python 3.12+
- [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) for
  temperatures, clocks, fans and power. The installer offers to download the official
  v0.9.6 release (SHA256-checked) and configure its web server on port 8085
  (`python monitor.py instalar-lhm` does the same). Without it, everything else still works
  and sensor fields stay empty.

## Install from source

```powershell
git clone https://github.com/SrCortez/mypc-monitor.git
cd mypc-monitor
powershell -ExecutionPolicy Bypass -File install.ps1
```

The script asks for administrator rights, installs the dependencies, registers three
scheduled tasks (`MyPC Monitor - Coletor`, `MyPC Monitor - LibreHardwareMonitor`,
`MyPC Monitor - Overlay`, all at logon) and creates Start menu and desktop shortcuts.

Uninstall (removes the scheduled tasks, keeps your data):

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1 -Uninstall
```

## Everyday commands

```powershell
python monitor.py interface        # open the window
python monitor.py diagnostico      # why is there no data? (exit code 1 if something failed)
python monitor.py tipos            # space by file type, in the terminal
python monitor.py picos --horas 6  # CPU / temperature spikes and who caused them
python monitor.py coletar          # the 24/7 loop (the scheduled task runs this)
```

## Configuration

Data lives in `%LOCALAPPDATA%\mypc-monitor` (database, log, preferences, disk scans).
To move it — preferably off the system disk and **never** into a cloud-synced folder — create
`local.json` next to `monitor.py`:

```json
{"pasta_dados": "D:\\mypc-monitor"}
```

Other keys: `"armazenamento": false` turns off disk scans, and `"campos_sem_sensor"` lists
sensor fields your machine does not have (for example a mini PC without a dedicated GPU),
so `diagnostico` does not report them as failures and the window and overlay hide them.

Cleanup rules and the low-space threshold are in `regras.json` inside the data folder,
created on first use with generic rules (temporary files, old installers and archives in
Downloads, the Recycle Bin) and a 10 GB alert on the system drive. The alert goes to the
log by default; set `"notificar": {"script": "C:\\path\\to\\notify.py"}` to call your own
script (`python notify.py aviso --canal "MyPC Monitor" --texto "<message>"`).

## Tests

```powershell
python -m pytest tests/ -q
```

Always `python -m pytest` (the repository root has to be on `sys.path`). Test fixtures are
real captures from a Windows machine (sensor JSON, Event Log records, SRUM rows), not
hand-written mocks.

## Design notes

- Missing is `None`, never zero; zero is zero, never missing. Gaps in a chart are drawn
  as gaps.
- A collection failure never stops the collector; repeated warnings are only logged on
  state transitions.
- Sensor values are stored as scaled integers; timestamps are `REAL`.

## Building the installer

```powershell
python -m pip install -r requirements.txt pyinstaller
powershell -ExecutionPolicy Bypass -File empacotar\construir.ps1
```

Needs [Inno Setup 6](https://jrsoftware.org/isdl.php). The result is in `dist\`.

## Support

This project is free and stays free. If it helped you, a small donation keeps development going: [donate with Pix](https://livepix.gg/srcortez). Pix only works from a Brazilian bank account. Donating unlocks nothing extra.

## License

[MIT](LICENSE). The Windows installer bundles PyQt6 (GPL-3.0), so the binary build is
distributed under the GPL-3.0; see [third-party notices](empacotar/THIRD-PARTY-NOTICES.txt).
