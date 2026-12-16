"""Ligar e desligar o overlay pela janela principal (02/11/2026).

O overlay e' outro processo (`monitor.py overlay`), aberto no logon pela
tarefa `MyPC Monitor - Overlay` -- que continua registrada, mas o overlay so'
fica aberto se a ultima escolha do dono foi "ligado"
(`overlay_preferencias.ligado`). Assim mudar o comportamento nao exige rodar
o `setup` como administrador de novo.

Tres pecas:

- `aberto()`: o mutex `Local\\MyPCMonitorOverlay`, tomado pelo overlay ao
  subir. Tambem barra um segundo overlay (logon + chave ao mesmo tempo). O
  overlay da tarefa roda elevado; `instancia.existe` conta acesso negado como
  "existe", que e' o certo aqui.
- `abrir_processo()`: `pythonw monitor.py overlay`, sem console e solto da
  janela principal -- fechar a janela nao fecha o overlay.
- `pedir_para_fechar()` / `ServidorDoOverlay`: canal local, `sair` -> `ok`,
  no mesmo esquema de `janela_unica` (prazo total, nunca pendura, so' o
  proprio usuario entra).
"""

import os
import subprocess
import sys
import time
from pathlib import Path

from PyQt6.QtNetwork import QLocalServer, QLocalSocket

from mypc_monitor import congelado, instancia
from mypc_monitor.gui import overlay_preferencias

NOME_MUTEX = "Local\\MyPCMonitorOverlay"
NOME_CANAL = "MyPCMonitorOverlay"

RAIZ = Path(__file__).resolve().parent.parent.parent
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


def aberto(nome_mutex=None):
    """True se algum overlay esta aberto. Falha ao consultar conta como
    fechado: o pior caso e' tentar abrir um, que o mutex barra."""
    try:
        return instancia.existe(nome_mutex if nome_mutex is not None else NOME_MUTEX)
    except OSError:
        return False


def pythonw():
    """O `pythonw.exe` ao lado do Python atual (sem console); se nao existir,
    o proprio Python atual."""
    candidato = Path(sys.executable).with_name("pythonw.exe")
    return str(candidato) if candidato.exists() else sys.executable


def abrir_processo(popen=None):
    """Abre `pythonw monitor.py overlay` (ou `"MyPC Monitor.exe" overlay`).
    True se o processo foi criado."""
    popen = popen if popen is not None else subprocess.Popen
    ambiente = None
    if congelado.ativo():
        # O overlay vive mais que esta janela: o bootloader nao pode trata-lo
        # como subprocesso dela.
        ambiente = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    try:
        popen(
            congelado.comando("overlay", python=pythonw()),
            cwd=str(congelado.pasta_do_programa()),
            env=ambiente,
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
            close_fds=True,
        )
        return True
    except Exception:
        return False


def _restante_ms(prazo):
    return int((prazo - time.monotonic()) * 1000)


def pedir_para_fechar(nome=None, espera_ms=2000):
    """True se um overlay respondeu que vai sair; False se nao ha overlay ou
    ele nao respondeu dentro de `espera_ms` (prazo TOTAL)."""
    nome = nome if nome is not None else NOME_CANAL
    prazo = time.monotonic() + espera_ms / 1000
    socket = QLocalSocket()
    try:
        socket.connectToServer(nome)
        restante = _restante_ms(prazo)
        if restante <= 0 or not socket.waitForConnected(restante):
            return False
        socket.write(b"sair\n")
        socket.flush()
        while not socket.canReadLine():
            restante = _restante_ms(prazo)
            if restante <= 0 or not socket.waitForReadyRead(restante):
                return False
        return bytes(socket.readLine()).strip() == b"ok"
    except Exception:
        return False
    finally:
        try:
            socket.abort()
        except Exception:
            pass


class ServidorDoOverlay:
    """Escuta o pedido da janela principal para o overlay sair. `ao_sair` e'
    chamado uma vez por pedido `sair`; a resposta `ok` vai mesmo se ele falhar
    (o pedinte so' quer saber que o recado chegou)."""

    def __init__(self, ao_sair, nome=None):
        nome = nome if nome is not None else NOME_CANAL
        self._ao_sair = ao_sair
        self._conexoes = set()
        self._servidor = QLocalServer()
        try:
            QLocalServer.removeServer(nome)
        except Exception:
            pass
        try:
            self._servidor.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        except Exception:
            pass
        self._servidor.newConnection.connect(self._nova_conexao)
        self.escutando = bool(self._servidor.listen(nome))

    # Os slots nunca lancam: no PyQt6 uma excecao num slot aborta o processo.

    def _nova_conexao(self):
        try:
            while self._servidor.hasPendingConnections():
                socket = self._servidor.nextPendingConnection()
                if socket is None:
                    break
                self._conexoes.add(socket)
                socket.readyRead.connect(lambda s=socket: self._ler(s))
                socket.disconnected.connect(lambda s=socket: self._largar(s))
        except Exception:
            pass

    def _ler(self, socket):
        try:
            while socket.canReadLine():
                if bytes(socket.readLine()).strip() != b"sair":
                    continue
                socket.write(b"ok\n")
                socket.flush()
                socket.waitForBytesWritten(500)
                try:
                    self._ao_sair()
                except Exception:
                    pass
        except Exception:
            pass

    def _largar(self, socket):
        try:
            self._conexoes.discard(socket)
            socket.deleteLater()
        except Exception:
            pass

    def fechar(self):
        try:
            for socket in list(self._conexoes):
                socket.abort()
            self._conexoes.clear()
            self._servidor.close()
        except Exception:
            pass


def ligar(caminho=None, esta_aberto=None, abrir=None):
    """Grava "ligado" e abre o overlay se ainda nao houver um. Devolve se o
    overlay esta (ou foi) aberto."""
    esta_aberto = esta_aberto if esta_aberto is not None else aberto
    abrir = abrir if abrir is not None else abrir_processo
    overlay_preferencias.definir_ligado(True, caminho)
    if esta_aberto():
        return True
    return abrir()


def desligar(caminho=None, fechar=None):
    """Grava "desligado" ANTES de pedir para fechar: se o overlay nao
    responder, pelo menos nao volta no proximo logon."""
    fechar = fechar if fechar is not None else pedir_para_fechar
    overlay_preferencias.definir_ligado(False, caminho)
    return fechar()
