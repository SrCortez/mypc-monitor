"""Janela unica (spec 2026-10-23 §6): abrir o programa de novo traz a janela
que ja esta aberta para a frente, em vez de abrir uma segunda.

Mecanismo: a primeira janela e' DONA de um `QLocalServer` (no Windows, um
named pipe). Quem abre depois conecta, e a conversa e' de tres linhas:

    dono    -> "<pid>\\n"      assim que aceita
    pedinte -> "mostrar\\n"    depois de `AllowSetForegroundWindow(pid)`
    dono    -> "ok\\n"         depois de se trazer para a frente

Por que o PID: o Windows so' deixa um processo tomar o primeiro plano se quem
esta nele permitir. Quem acabou de ser aberto pelo usuario (o pedinte) tem
esse direito; o dono, parado em segundo plano, nao -- sem a permissao, o
`SetForegroundWindow` dele so' faz o botao piscar na barra de tarefas.

Nome proprio, sem relacao com o mutex do coletor (`Local\\MyPCMonitorColetor`,
`mypc_monitor/instancia.py`) nem com o overlay, que e' outro processo e nao
entra nesta regra.

O pedinte nunca fica pendurado: toda espera tem prazo, e qualquer falha
(sem dono, dono travado que aceita e nao responde, resposta torta) devolve
False -- e quem chamou abre uma janela nova normalmente. Ele tambem nunca
escreve em `sys.stdout`: sob `pythonw.exe` ele e' None.

Dona travada (medido na revisao de 23/10/2026): no Windows o mesmo nome aceita
varios servidores, mas enquanto a dona travada estiver viva TODO pedido cai
nela (8 de 8). Entao cada nova abertura espera o prazo (3 s), recebe False e abre
MAIS uma janela -- e nenhuma dessas novas pode ser trazida por uma abertura
seguinte ate' a travada morrer. Aceito (spec §6: "se travar, uma nova abre");
o que nao pode e' pendurar, e isso o prazo garante.

O canal so' aceita o proprio usuario (`UserAccessOption`): o DACL padrao do
pipe deixa Administradores e SYSTEM entrarem; com a opcao, so' o SID do
usuario -- o mesmo elevado ou nao.
"""

import ctypes
import os
import time

from PyQt6.QtCore import Qt
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

NOME = "MyPCMonitorJanela"


def _permitir_primeiro_plano(pid):
    """`AllowSetForegroundWindow(pid)`: deixa o dono tomar o primeiro plano.
    Nunca lanca -- sem a permissao a janela so' pisca, mas ainda aparece."""
    try:
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.AllowSetForegroundWindow.argtypes = (wintypes.DWORD,)
        user32.AllowSetForegroundWindow.restype = wintypes.BOOL
        user32.AllowSetForegroundWindow(pid)
    except Exception:
        pass


def _set_foreground_window(hwnd):
    try:
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        # HWND e' ponteiro: o `argtypes` padrao (c_int) truncaria em 64 bits.
        user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
        user32.SetForegroundWindow.restype = wintypes.BOOL
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def _restante_ms(prazo):
    return int((prazo - time.monotonic()) * 1000)


def _ler_linha(socket, prazo):
    """Uma linha, ou None se o prazo acabar ou a conexao cair antes."""
    while not socket.canReadLine():
        restante = _restante_ms(prazo)
        if restante <= 0:
            return None
        if not socket.waitForReadyRead(restante):
            return None
    return bytes(socket.readLine()).strip()


def pedir_para_a_existente(nome=None, espera_ms=3000):
    """True se uma janela dona respondeu que veio para a frente; False se nao
    ha dona, ou se ela nao respondeu dentro de `espera_ms` (prazo TOTAL).
    Usa as esperas bloqueantes do `QLocalSocket`: funciona sem `QApplication`,
    entao o segundo processo nem cria uma.

    Por que 3 s: sem dona o connect falha na hora e ninguem espera; o prazo
    so' conta com uma dona viva. A dona escuta antes de montar a `Janela`,
    que leva ~1,3 s (medido em 23/10/2026) -- com 1,5 s uma segunda abertura
    nesse intervalo estourava o prazo e abria outra janela. O custo e' com
    uma dona travada: 3 s por abertura antes de abrir outra, aceito."""
    if nome is None:
        nome = NOME
    prazo = time.monotonic() + espera_ms / 1000
    socket = QLocalSocket()
    try:
        socket.connectToServer(nome)
        restante = _restante_ms(prazo)
        if restante <= 0 or not socket.waitForConnected(restante):
            return False
        linha = _ler_linha(socket, prazo)
        if linha is None:
            return False
        try:
            pid = int(linha)
        except ValueError:
            return False
        _permitir_primeiro_plano(pid)
        socket.write(b"mostrar\n")
        socket.flush()
        return _ler_linha(socket, prazo) == b"ok"
    except Exception:
        return False
    finally:
        try:
            socket.abort()
        except Exception:
            pass


def trazer_para_frente(janela, set_foreground=None):
    """Restaura (so' se minimizada), sobe e ativa; e chama o
    `SetForegroundWindow` do Windows, que e' o que de fato toma o primeiro
    plano com a permissao do pedinte.

    Restaurar tirando SO' o bit de minimizada: `showNormal()` limparia tambem
    o maximizado, e uma janela maximizada e depois minimizada voltaria em
    tamanho normal."""
    if set_foreground is None:
        set_foreground = _set_foreground_window
    if janela.isMinimized():
        janela.setWindowState(
            (janela.windowState() & ~Qt.WindowState.WindowMinimized)
            | Qt.WindowState.WindowActive
        )
    janela.raise_()
    janela.activateWindow()
    set_foreground(int(janela.winId()))


class ServidorDaJanela:
    """Escuta os pedidos de quem abre o programa de novo. `escutando` diz se
    o `listen` pegou; se nao pegou, a janela segue funcionando, so' nao sera
    trazida por uma segunda abertura.

    `janela` pode ser None na criacao e preenchida depois (`servidor.janela =
    ...`): o `cmd_interface` escuta ANTES de montar a `Janela`, que leva
    segundos, para uma segunda abertura nesse intervalo nao abrir outra. O
    pedido que chegar antes espera no pipe ate' o `exec()` -- quando a janela
    ja existe."""

    def __init__(self, janela=None, nome=None, trazer=None, pid=None):
        if nome is None:
            nome = NOME
        self.janela = janela
        self._trazer = trazer if trazer is not None else trazer_para_frente
        self._pid = pid if pid is not None else os.getpid()
        self._conexoes = set()
        self._servidor = QLocalServer()
        # No Unix o arquivo do socket de um dono morto sobra e segura o
        # `listen`; no Windows o pipe some com o processo e isto nao faz mal.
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

    # Os slots nunca lancam: no PyQt6 uma excecao num slot aborta o processo,
    # e a janela de verdade morreria porque alguem abriu o programa de novo.

    def _nova_conexao(self):
        try:
            while self._servidor.hasPendingConnections():
                socket = self._servidor.nextPendingConnection()
                if socket is None:
                    break
                self._conexoes.add(socket)
                socket.readyRead.connect(lambda s=socket: self._ler(s))
                socket.disconnected.connect(lambda s=socket: self._largar(s))
                socket.write(f"{self._pid}\n".encode("ascii"))
                socket.flush()
        except Exception:
            pass

    def _ler(self, socket):
        try:
            while socket.canReadLine():
                linha = bytes(socket.readLine()).strip()
                if linha != b"mostrar":
                    continue
                try:
                    self._trazer(self.janela)
                except Exception:
                    pass
                socket.write(b"ok\n")
                socket.flush()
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
