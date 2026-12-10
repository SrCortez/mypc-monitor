"""Importacao do SRUM em quatro etapas (spec principal, secao 9; spec
2026-09-18, secao 5): extrair, converter, validar, alimentar.

Roda num PROCESSO SEPARADO, disparado pelo coletor uma vez por dia: a copia
leva ~4,6 s e a leitura ~12,7 s (medido), o que nao cabe no laco de 5 s.
Falha em qualquer etapa vai para quarentena em `srum_importacoes` e nao afeta
mais nada. Este processo NAO escreve no `coletor.log` -- dois processos no
mesmo arquivo rotativo se atropelam; o resultado fica no banco, e o
`diagnostico` o mostra.
"""

import ctypes
import subprocess
import sys
import time
from pathlib import Path

from mypc_monitor import banco, srum
from mypc_monitor import local

ORIGEM = r"C:\Windows\System32\sru\SRUDB.dat"
COPIA_PADRAO = local.pasta_dados() / "srum" / "SRUDB.dat"
TEMPO_MAXIMO_DA_COPIA_S = 300
MONITOR_PY = Path(__file__).resolve().parents[1] / "monitor.py"

# Uma importacao leva ~20 s (medido). `rodando` ha mais de 1 h e' processo
# que morreu sem fechar a linha -- o coletor dispara de novo, e o
# diagnostico acusa.
IMPORTACAO_MORTA_S = 3600.0


class Quarentena(Exception):
    def __init__(self, etapa, motivo):
        super().__init__(f"{etapa}: {motivo}")
        self.etapa = etapa
        self.motivo = motivo


def eh_administrador():
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False


def copiar_srum(destino=COPIA_PADRAO, administrador=eh_administrador, rodar=subprocess.run):
    """Copia o SRUM travado por uma copia de sombra (VSS). So' le o original.

    A copia do dia anterior e' apagada antes: `esentutl /y` nao sobrescreve.
    So' se apaga o que esta em `destino`, que e' nosso.
    """
    if not administrador():
        raise Quarentena("extrair", "sem privilégio de administrador")
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    if destino.exists():
        destino.unlink()
    resultado = rodar(
        ["esentutl.exe", "/y", ORIGEM, "/vss", "/d", str(destino)],
        capture_output=True, text=True, timeout=TEMPO_MAXIMO_DA_COPIA_S,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if resultado.returncode != 0 or not destino.exists():
        saida = (resultado.stderr or resultado.stdout or "").strip().splitlines()
        ultima = saida[-1] if saida else "sem saida"
        raise Quarentena("extrair", f"esentutl saiu com {resultado.returncode} -- {ultima}")
    return destino


def importar(conexao, relogio=None, extrair=None, ler=None, minimo_horas=srum.MINIMO_HORAS):
    """Cada etapa com o seu `try` e o seu nome na quarentena: um disco cheio
    na etapa de alimentar nao pode aparecer como "SRUM ilegivel"."""
    relogio = relogio if relogio is not None else time.time
    extrair = extrair if extrair is not None else copiar_srum
    ler = ler if ler is not None else srum.ler_ese
    inicio = relogio()
    banco.iniciar_importacao_srum(conexao, inicio)
    try:
        try:
            copia = extrair()
        except Quarentena:
            raise
        except Exception as erro:
            raise Quarentena("extrair", str(erro))
        try:
            horas, estatisticas = srum.converter(ler(copia))
        except Exception as erro:
            raise Quarentena("converter", str(erro))
        horas, descartadas = srum.descartar_fora_da_janela(horas, inicio)
        motivo = srum.validar(horas, estatisticas, inicio, minimo_horas, descartadas)
        if motivo is not None:
            raise Quarentena("validar", motivo)
        try:
            banco.gravar_srum_horas(conexao, horas)
        except Exception as erro:
            raise Quarentena("alimentar", str(erro))
    except Quarentena as quarentena:
        banco.concluir_importacao_srum(
            conexao, inicio, relogio(), "quarentena", quarentena.etapa, quarentena.motivo
        )
        return {"estado": "quarentena", "etapa": quarentena.etapa, "motivo": quarentena.motivo}
    # As tres tabelas do SRUM carimbam a mesma hora com segundos ou um minuto
    # de diferenca: contar todo `hora_fim` distinto contaria cada hora ate
    # tres vezes. Conta so' a tabela de uso de recursos (`cpu_ciclos`).
    distintas = len({
        hora for (hora, _nome), valores in horas.items()
        if valores["cpu_ciclos"] is not None
    })
    banco.concluir_importacao_srum(conexao, inicio, relogio(), "ok", horas=distintas)
    return {"estado": "ok", "horas": distintas}


def lancar(caminho_db=None, popen=subprocess.Popen):
    """Dispara `monitor.py importar-srum` e NAO espera. `sys.executable` e' o
    `pythonw.exe` da tarefa agendada, que roda com privilegio mais alto -- o
    processo filho herda, e e' isso que deixa o `esentutl /vss` funcionar."""
    comando = [sys.executable, str(MONITOR_PY), "importar-srum"]
    if caminho_db is not None:
        comando += ["--db", str(caminho_db)]
    popen(
        comando,
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        close_fds=True,
    )
