"""Recria os atalhos do MyPC Monitor (area de trabalho e menu Iniciar) com o
icone e o AppUserModelID do processo -- sem o AppUserModelID a barra de
tarefas mostra o icone generico de app (ver `mypc_monitor/atalhos.py`).

    python ferramentas/criar_atalhos.py
    python ferramentas/criar_atalhos.py --raiz C:\\caminho\\do\\repositorio

Por padrao aponta para o repositorio onde este arquivo esta. Rodado de um
worktree, passar `--raiz` com o repositorio principal: o atalho de verdade
nunca deve abrir o codigo de um ramo em andamento.

Depois de rodar, uma janela ja aberta so' pega o icone novo ao ser aberta de
novo; se a barra insistir no icone antigo, e' o cache de icones do Windows.
"""

import argparse
import os
import sys
from pathlib import Path

if sys.stdout is not None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from mypc_monitor import atalhos  # noqa: E402

DESCRICAO = "Monitor de uso do computador: ao vivo, historico e sessoes"


def destinos():
    return [
        Path(os.environ["USERPROFILE"]) / "Desktop" / "MyPC Monitor.lnk",
        Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu"
        / "Programs" / "MyPC Monitor.lnk",
    ]


def fixado():
    """A copia que o Windows faz ao fixar o programa na barra de tarefas."""
    return (
        Path(os.environ["APPDATA"]) / "Microsoft" / "Internet Explorer"
        / "Quick Launch" / "User Pinned" / "TaskBar" / "MyPC Monitor.lnk"
    )


def corrigir_fixado():
    """Poe a identidade no atalho fixado, se houver; nunca fixa por conta
    propria. Sem ela, abrir pelo fixado mostra um segundo icone na barra."""
    destino = fixado()
    if not destino.exists():
        return None
    atalhos.gravar_app_id(destino)
    return destino


def main():
    argumentos = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    argumentos.add_argument("--raiz", default=str(RAIZ))
    raiz = Path(argumentos.parse_args().raiz).resolve()
    icone = raiz / "mypc_monitor" / "gui" / "icone.ico"
    if not (raiz / "monitor.py").exists() or not icone.exists():
        print(f"FALHOU: {raiz} nao tem monitor.py e o icone")
        return 1
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    for destino in destinos():
        atalhos.criar(
            destino, alvo=str(pythonw), argumentos="monitor.py interface",
            pasta=str(raiz), icone=str(icone), descricao=DESCRICAO,
        )
        lido = atalhos.ler(destino)
        print(f"[ok] {destino}\n     app_id={lido['app_id']} pasta={lido['pasta']}")
    destino = corrigir_fixado()
    if destino is not None:
        print(f"[ok] {destino}\n     app_id={atalhos.ler(destino)['app_id']}")
        print("     se a barra ainda mostrar dois icones: desafixe e fixe de novo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
