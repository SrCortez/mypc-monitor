"""Espaco livre e alerta (spec 2026-09-30, secao 6.5): avisa uma vez ao
cruzar para baixo do limite; rearma ao subir. O estado mora no banco para um
reinicio do coletor nao reenviar.

Correcao de 23/10/2026 (auditoria 4, I4 e M7): o `notificar.py` sai com 0 mesmo
quando nao consegue enviar, e o estado era gravado ANTES do envio -- um aviso
perdido (sem rede no instante em que o E: cruza o limite) nao era refeito
nunca. Hoje: `AVISO:` na saida e' falha; `avisado` so' e' gravado depois do
sucesso; enquanto nao avisou, cada checagem tenta de novo, no maximo
TENTATIVAS_MAX vezes por cruzamento; e so' rearma acima de
`limite + max(1 GB, 5%)`, para um disco oscilando no limite nao repicar.
"""

import os
import queue
import shutil
import subprocess
import sys
import time
from pathlib import Path

from mypc_monitor import congelado
from mypc_monitor.armazenamento import historico

GB = 1024 ** 3
TENTATIVAS_MAX = 10
MARGEM_MIN_BYTES = 1 * GB
MARGEM_FRACAO = 0.05
# Envio sem resposta ha' mais que isto (o notificar.py tem timeout de 60 s)
# deixa de bloquear nova tentativa: uma thread que morreu sem responder nao
# pode calar o alerta para sempre.
ENVIO_SEM_RESPOSTA_S = 180.0


def livre(raiz, uso=shutil.disk_usage):
    try:
        return uso(raiz).free
    except OSError:
        return None


def python_com_console(executavel=None, achar=None):
    """O `notificar.py` (script de notificacao opcional) faz `sys.stdout.reconfigure(...)` na
    primeira linha e morre sob `pythonw.exe` (stdout None) -- a mesma armadilha
    que o `monitor.py` ja pagou. Chamar sempre com o `python.exe` ao lado."""
    executavel = executavel if executavel is not None else sys.executable
    if congelado.ativo():
        # Empacotado, `sys.executable` e' o proprio programa: o script de
        # notificacao precisa de um Python instalado. None se nao houver.
        return (achar or shutil.which)("python")
    pasta, nome = os.path.split(executavel)
    if nome.lower() == "pythonw.exe":
        return os.path.join(pasta, "python.exe")
    return executavel


def avisar_telegram(script, texto, rodar=subprocess.run):
    """Nunca lanca. Devolve None se deu certo, ou a mensagem do erro."""
    caminho = Path(script)
    if not caminho.exists():
        return f"notificar.py não existe em {script}"
    python = python_com_console()
    if python is None:
        return "o script de notificação precisa do Python instalado e no PATH"
    try:
        feito = rodar(
            [python, str(caminho), "aviso", "--canal", "MyPC Monitor", "--texto", texto],
            cwd=str(caminho.parent), capture_output=True, text=True, timeout=60,
            creationflags=subprocess.CREATE_NO_WINDOW)
    except Exception as erro:
        return f"notificar.py falhou: {erro}"
    if feito.returncode != 0:
        return f"notificar.py saiu com código {feito.returncode}: {(feito.stderr or '').strip()[:200]}"
    # Por contrato o `aviso` do notificar.py sai com 0 mesmo sem enviar, e
    # escreve "AVISO: nao consegui notificar -- <motivo>". So' isso diz a falha.
    for saida in (feito.stderr, feito.stdout):
        for linha in (saida or "").splitlines():
            if "AVISO:" in linha:
                return f"notificar.py não enviou: {linha.strip()[:200]}"
    return None


def margem_de_rearme(limite_gb):
    return max(MARGEM_MIN_BYTES, limite_gb * GB * MARGEM_FRACAO)


class AlertaEspaco:
    """`notificar(texto, ao_terminar)` envia em segundo plano e chama
    `ao_terminar(falha)` -- None se enviou, ou o texto do erro -- de qualquer
    thread. A resposta so' entra numa fila: quem grava no banco e' o
    `verificar` seguinte, na thread do coletor (a conexao sqlite3 nao pode ser
    usada de outra thread)."""

    def __init__(self, conexao, notificar, relogio=time.time):
        self._conexao = conexao
        self._notificar = notificar
        self._relogio = relogio
        self._respostas = queue.Queue()
        self._em_voo = {}

    def _receber_respostas(self):
        while True:
            try:
                disco, desde, falha = self._respostas.get_nowait()
            except queue.Empty:
                return
            estado = historico.ler_alerta(self._conexao, disco)
            # `desde` identifica o cruzamento: a resposta atrasada de um
            # cruzamento ja' rearmado nao pode marcar como avisado o seguinte
            # (nem soltar o envio em voo dele).
            if estado is None or estado["desde"] != desde:
                continue
            self._em_voo.pop(disco, None)
            if falha is not None:
                continue
            if estado["abaixo"]:
                historico.gravar_alerta(self._conexao, disco, True, estado["desde"],
                                        avisado=True, tentativas=estado["tentativas"])

    def _enviar(self, disco, valor, limite_gb, estado, agora):
        tentativas = estado["tentativas"] + 1
        historico.gravar_alerta(self._conexao, disco, True, estado["desde"],
                                avisado=False, tentativas=tentativas)
        self._em_voo[disco] = agora
        texto = (f"Disco {disco} com {valor / GB:.1f} GB livres -- "
                 f"abaixo do limite de {limite_gb} GB").replace(".", ",")

        def ao_terminar(falha, disco=disco, desde=estado["desde"]):
            self._respostas.put((disco, desde, falha))

        try:
            self._notificar(texto, ao_terminar)
        except Exception as erro:
            ao_terminar(f"{type(erro).__name__}: {erro}")

    def verificar(self, livres, limites_gb):
        self._receber_respostas()
        agora = self._relogio()
        tentados = []
        for disco, limite_gb in limites_gb.items():
            valor = livres.get(disco)
            if valor is None:
                continue
            estado = historico.ler_alerta(self._conexao, disco)
            estava_abaixo = estado is not None and estado["abaixo"]
            if estava_abaixo:
                if valor > limite_gb * GB + margem_de_rearme(limite_gb):
                    historico.gravar_alerta(self._conexao, disco, False, agora)
                    self._em_voo.pop(disco, None)
                    continue
                if valor >= limite_gb * GB:
                    # Na faixa da histerese: nem rearma nem reenvia -- o texto
                    # diria "abaixo do limite" com o disco acima dele.
                    continue
            elif valor < limite_gb * GB:
                historico.gravar_alerta(self._conexao, disco, True, agora)
                estado = historico.ler_alerta(self._conexao, disco)
            else:
                continue
            if estado["avisado"] or estado["tentativas"] >= TENTATIVAS_MAX:
                continue
            enviado_em = self._em_voo.get(disco)
            if enviado_em is not None and agora - enviado_em < ENVIO_SEM_RESPOSTA_S:
                continue
            self._enviar(disco, valor, limite_gb, estado, agora)
            tentados.append(disco)
        self._receber_respostas()
        return tentados
