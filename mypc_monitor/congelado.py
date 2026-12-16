"""O programa empacotado pelo PyInstaller (`MyPC Monitor.exe`).

Rodando do codigo-fonte, o programa se chama de volta com
`<python> monitor.py <subcomando>`. Empacotado nao existe `python.exe` nem
`monitor.py`: e' o proprio `.exe` com o subcomando. Tudo que precisa saber
disso pergunta aqui.
"""

import sys
from pathlib import Path

MONITOR_PY = Path(__file__).resolve().parents[1] / "monitor.py"


def ativo():
    return bool(getattr(sys, "frozen", False))


def pasta_do_programa():
    """A pasta do `.exe` (empacotado) ou a raiz do repositorio (fonte)."""
    if ativo():
        return Path(sys.executable).parent
    return MONITOR_PY.parent


def comando(subcomando, *argumentos, python=None):
    if ativo():
        return [sys.executable, subcomando, *argumentos]
    return [python or sys.executable, str(MONITOR_PY), subcomando, *argumentos]
