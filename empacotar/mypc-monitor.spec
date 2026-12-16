# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller, modo pasta (onedir): menos falso positivo de antivirus que o
arquivo unico, e abre mais rapido. Rodar por `empacotar/construir.ps1`."""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
    VarStruct, VSVersionInfo)

raiz = Path(SPECPATH).parent
sys.path.insert(0, str(raiz))
from mypc_monitor.versao import VERSAO  # noqa: E402

icone = str(raiz / "mypc_monitor" / "gui" / "icone.ico")
numeros = tuple(int(p) for p in VERSAO.split(".")) + (0,)
info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numeros, prodvers=numeros),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("CompanyName", "SrCortez"),
            StringStruct("FileDescription", "MyPC Monitor"),
            StringStruct("FileVersion", VERSAO),
            StringStruct("InternalName", "MyPC Monitor"),
            StringStruct("OriginalFilename", "MyPC Monitor.exe"),
            StringStruct("ProductName", "MyPC Monitor"),
            StringStruct("ProductVersion", VERSAO),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

ocultos = (
    collect_submodules("mypc_monitor")
    + collect_submodules("dissect.esedb")
    + collect_submodules("dissect.cstruct")
    + collect_submodules("dissect.util")
    + ["win32pdh", "win32evtlog", "win32api", "win32con", "win32timezone",
       "pythoncom", "pywintypes", "win32com.client", "win32com.propsys.propsys",
       "win32com.propsys.pscon"]
)

a = Analysis(
    [str(raiz / "monitor.py")],
    pathex=[str(raiz)],
    datas=[(icone, "mypc_monitor/gui")],
    hiddenimports=ocultos,
    # pyqtgraph importa estes se existirem; o programa nao usa nenhum
    excludes=["tkinter", "pytest", "matplotlib", "IPython", "PIL", "scipy", "pandas",
              "PyQt5", "PySide2", "PySide6", "numba", "llvmlite", "OpenGL", "cupy",
              "h5py", "jupyter_rfb", "torch"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MyPC Monitor",
    console=False,
    icon=icone,
    version=info,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="MyPC Monitor", upx=False)
