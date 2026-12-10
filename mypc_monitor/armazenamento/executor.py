"""`monitor.py varrer-discos` (spec 2026-09-30, secao 6.4): varre os discos
de um pedido em paralelo (uma thread e uma conexao por disco), grava a foto
de cada um e o resumo do dia. Um disco que falha nao impede os outros."""

import ctypes
import shutil
import string
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mypc_monitor import banco
from mypc_monitor.armazenamento import foto, historico, varredura

LIMIAR_PASTA_HISTORICO = 100 * 1024 * 1024
DRIVE_FIXED = 3
MONITOR_PY = Path(__file__).resolve().parents[2] / "monitor.py"


def discos_fixos():
    resultado = {}
    tipo = ctypes.windll.kernel32.GetDriveTypeW
    for letra in string.ascii_uppercase:
        raiz = f"{letra}:\\"
        if tipo(raiz) == DRIVE_FIXED:
            resultado[f"{letra}:"] = raiz
    return resultado


def _varrer_um(disco, raiz, pedido_id, caminho_db, diretorio_fotos, varrer, uso, relogio):
    conexao = banco.abrir(caminho_db)
    try:
        historico.gravar_progresso(conexao, disco, "rodando", 0, relogio())

        def progredir(vistos):
            historico.gravar_progresso(conexao, disco, "rodando", vistos, relogio())

        try:
            resultado = varrer(raiz, ao_progredir=progredir)
            destino = foto.caminho_foto(disco, diretorio_fotos)
            foto.gravar(resultado, destino, disco)
            espaco = uso(raiz)
            leitura = foto.abrir(destino)
            try:
                pastas = foto.pastas_acima(leitura, LIMIAR_PASTA_HISTORICO)
            finally:
                leitura.close()
            agora = relogio()
            historico.gravar_dia(conexao, historico.dia_de(agora), disco, {
                "total": espaco.total, "livre": espaco.free, "usado": espaco.used,
                "arquivos": resultado.total_arquivos,
                "pulados_reparse": resultado.pulados_reparse,
                "sem_permissao": resultado.sem_permissao,
                "duracao_s": resultado.fim - resultado.inicio,
                "categorias": {c: v[0] for c, v in resultado.categorias.items()},
                "pastas": pastas,
            })
            historico.gravar_progresso(conexao, disco, "concluido", resultado.total_arquivos, agora)
            return "ok"
        except Exception as erro:
            mensagem = f"{type(erro).__name__}: {erro}"
            historico.gravar_progresso(conexao, disco, "erro", 0, relogio(), erro=mensagem)
            return mensagem
    finally:
        conexao.close()


def executar(pedido_id, caminho_db=None, diretorio_fotos=None, discos=None,
             varrer=varredura.varrer, uso=shutil.disk_usage, relogio=time.time):
    discos = discos if discos is not None else discos_fixos()
    conexao = banco.abrir(caminho_db)
    try:
        pedido = conexao.execute("SELECT disco FROM armaz_pedidos WHERE id = ?",
                                 (pedido_id,)).fetchone()
        if pedido is not None and pedido[0] is not None:
            discos = {d: r for d, r in discos.items() if d == pedido[0]}
            if not discos:
                # Sem isto, zero tarefas e zero erros davam 'concluido' sem varrer nada.
                historico.marcar(conexao, pedido_id, "com_erro", relogio(),
                                 erro=f"disco {pedido[0]} não encontrado ou não é fixo")
                return {}
        historico.marcar(conexao, pedido_id, "rodando", relogio())
        with ThreadPoolExecutor(max_workers=max(1, len(discos))) as grupo:
            futuros = {d: grupo.submit(_varrer_um, d, r, pedido_id, caminho_db,
                                       diretorio_fotos, varrer, uso, relogio)
                       for d, r in discos.items()}
            resultado = {d: f.result() for d, f in futuros.items()}
        erros = [f"{d} {m}" for d, m in resultado.items() if m != "ok"]
        historico.marcar(conexao, pedido_id, "com_erro" if erros else "concluido", relogio(),
                         erro="; ".join(erros) if erros else None)
        return resultado
    finally:
        conexao.close()


def lancar(pedido_id, caminho_db=None, popen=subprocess.Popen):
    """Mesmo padrao de `importar_srum.lancar`: nao espera, sem janela, herda o
    admin da tarefa agendada."""
    comando = [sys.executable, str(MONITOR_PY), "varrer-discos", "--pedido", str(pedido_id)]
    if caminho_db is not None:
        comando += ["--db", str(caminho_db)]
    popen(comando, creationflags=subprocess.CREATE_NO_WINDOW,
          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
          close_fds=True)
