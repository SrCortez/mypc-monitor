"""Conserta os dados ja gravados pelo codigo antigo (auditoria de 22/10/2026).

A logica mora em `mypc_monitor/conserto.py` (testada em
`tests/test_consertar_dados.py`); isto e' so' a linha de comando.

Uso:
    python ferramentas/consertar_dados.py [--db CAMINHO] [--evtx ARQUIVO] [--aplicar]

Sem `--aplicar` so' relata o que faria (pode rodar com o coletor ligado).
Com `--aplicar` recusa se o coletor estiver rodando, faz a copia de
seguranca em `<pasta do banco>\\backup\\` e conserta. Sai com 0 se deu
certo e 1 se recusou ou falhou.
"""

import sys

# pythonw.exe: sys.stdout/sys.stderr valem None (armadilha ja paga).
if sys.stdout is not None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import argparse  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mypc_monitor import conserto  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description="Conserta os dados ja gravados no banco.")
    parser.add_argument("--db", default=None, help="banco (padrao: monitor.db na pasta de dados do local.py)")
    parser.add_argument("--evtx", default=None,
                        help="copia .evtx do log System (padrao: o Event Log vivo)")
    parser.add_argument("--aplicar", action="store_true",
                        help="grava de verdade (sem isto, so' relata)")
    args = parser.parse_args(argv)
    return conserto.executar(caminho_db=args.db, aplicar=args.aplicar, evtx=args.evtx)


if __name__ == "__main__":
    sys.exit(main())
