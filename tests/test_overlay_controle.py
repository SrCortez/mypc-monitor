"""Ligar e desligar o overlay pela janela principal (02/11/2026).

O overlay e' outro processo. A janela principal sabe se ele esta aberto pelo
mutex `Local\\MyPCMonitorOverlay`, abre um novo com `pythonw monitor.py
overlay`, e pede para ele fechar por um canal local (`sair` -> `ok`).

Como em `test_janela_unica.py`: o cliente usa esperas bloqueantes, entao roda
num thread enquanto este bombeia os eventos do servidor; cada teste usa nomes
proprios (uuid), para nunca falar com o overlay de verdade desta maquina.
"""

import sys
import threading
import time
import uuid
from pathlib import Path

from PyQt6.QtCore import QCoreApplication

from mypc_monitor import instancia
from mypc_monitor.gui import overlay_controle, overlay_preferencias


def _nome():
    return f"MyPCMonitorOverlayTeste-{uuid.uuid4().hex}"


def _bombear_ate(condicao, prazo_s):
    fim = time.monotonic() + prazo_s
    while time.monotonic() < fim:
        QCoreApplication.processEvents()
        if condicao():
            return True
        time.sleep(0.01)
    QCoreApplication.processEvents()
    return condicao()


def _pedir_em_thread(nome, espera_ms=2000):
    resultado = []
    fio = threading.Thread(
        target=lambda: resultado.append(
            overlay_controle.pedir_para_fechar(nome, espera_ms=espera_ms)
        ),
        daemon=True,
    )
    fio.start()
    assert _bombear_ate(lambda: not fio.is_alive(), 10), "o pedido pendurou"
    return resultado[0]


# --- esta aberto? ------------------------------------------------------------

def test_aberto_segue_o_mutex():
    nome = "Local\\" + _nome()
    assert overlay_controle.aberto(nome) is False
    trava = instancia.tomar(nome)
    try:
        assert trava is not None
        assert overlay_controle.aberto(nome) is True
    finally:
        instancia.soltar(trava)
    assert overlay_controle.aberto(nome) is False


def test_mutex_do_overlay_nao_e_o_do_coletor():
    assert overlay_controle.NOME_MUTEX != instancia.NOME_MUTEX
    assert overlay_controle.NOME_MUTEX.startswith("Local\\")


# --- pedir para fechar -------------------------------------------------------

def test_sem_overlay_o_pedido_devolve_false_na_hora():
    inicio = time.monotonic()
    assert overlay_controle.pedir_para_fechar(_nome(), espera_ms=2000) is False
    assert time.monotonic() - inicio < 1.0


def test_pedido_chega_ao_overlay_e_ele_sai_uma_vez():
    nome = _nome()
    saidas = []
    servidor = overlay_controle.ServidorDoOverlay(lambda: saidas.append(1), nome=nome)
    try:
        assert servidor.escutando
        assert _pedir_em_thread(nome) is True
        _bombear_ate(lambda: False, 0.2)
    finally:
        servidor.fechar()
    assert saidas == [1]


def test_linha_desconhecida_nao_faz_o_overlay_sair():
    from PyQt6.QtNetwork import QLocalSocket

    nome = _nome()
    saidas = []
    servidor = overlay_controle.ServidorDoOverlay(lambda: saidas.append(1), nome=nome)
    resposta = []

    def cliente():
        socket = QLocalSocket()
        socket.connectToServer(nome)
        socket.waitForConnected(1000)
        socket.write(b"mostrar\n")
        socket.flush()
        socket.waitForBytesWritten(1000)
        resposta.append(socket.waitForReadyRead(300))
        socket.abort()

    try:
        fio = threading.Thread(target=cliente, daemon=True)
        fio.start()
        assert _bombear_ate(lambda: not fio.is_alive(), 10)
    finally:
        servidor.fechar()
    assert saidas == []
    assert resposta == [False]


def test_falha_ao_sair_nao_derruba_o_servidor_e_ainda_responde():
    nome = _nome()

    def explode():
        raise RuntimeError("falhou")

    servidor = overlay_controle.ServidorDoOverlay(explode, nome=nome)
    try:
        assert _pedir_em_thread(nome) is True
    finally:
        servidor.fechar()


def test_servidor_so_aceita_o_proprio_usuario(monkeypatch):
    opcoes = []
    original = overlay_controle.QLocalServer.setSocketOptions
    monkeypatch.setattr(
        overlay_controle.QLocalServer,
        "setSocketOptions",
        lambda self, opcao: (opcoes.append(opcao), original(self, opcao))[1],
    )
    servidor = overlay_controle.ServidorDoOverlay(lambda: None, nome=_nome())
    servidor.fechar()
    assert opcoes == [overlay_controle.QLocalServer.SocketOption.UserAccessOption]


# --- abrir o processo --------------------------------------------------------

def test_abrir_roda_pythonw_com_o_monitor_e_o_comando_overlay():
    chamadas = []

    def popen(argumentos, **opcoes):
        chamadas.append((argumentos, opcoes))

    assert overlay_controle.abrir_processo(popen=popen) is True
    argumentos, opcoes = chamadas[0]
    executavel = Path(argumentos[0])
    assert executavel.name.lower() == "pythonw.exe"
    assert executavel.exists()
    assert Path(argumentos[1]) == Path(overlay_controle.RAIZ) / "monitor.py"
    assert Path(argumentos[1]).exists()
    assert argumentos[2:] == ["overlay"]
    assert opcoes["cwd"] == str(overlay_controle.RAIZ)
    assert opcoes["creationflags"] & overlay_controle.DETACHED_PROCESS


def test_pythonw_ao_lado_do_python_atual():
    caminho = overlay_controle.pythonw()
    assert Path(caminho).parent == Path(sys.executable).parent
    assert Path(caminho).name.lower() == "pythonw.exe"


def test_abrir_que_falha_devolve_false_sem_lancar():
    def popen(_argumentos, **_opcoes):
        raise OSError("sem executavel")

    assert overlay_controle.abrir_processo(popen=popen) is False


# --- ligar e desligar --------------------------------------------------------

def test_ligar_grava_e_abre_quando_nao_esta_aberto(tmp_path):
    caminho = tmp_path / "overlay.json"
    abertos = []
    overlay_controle.ligar(
        caminho, esta_aberto=lambda: False, abrir=lambda: abertos.append(1) or True
    )
    assert overlay_preferencias.ligado(caminho) is True
    assert abertos == [1]


def test_ligar_com_overlay_ja_aberto_nao_abre_outro(tmp_path):
    caminho = tmp_path / "overlay.json"
    abertos = []
    overlay_controle.ligar(
        caminho, esta_aberto=lambda: True, abrir=lambda: abertos.append(1) or True
    )
    assert overlay_preferencias.ligado(caminho) is True
    assert abertos == []


def test_desligar_grava_antes_de_pedir_para_fechar(tmp_path):
    # O overlay, ao sair, tambem grava "desligado"; gravar ANTES garante que
    # um overlay que nao respondeu nao volte no proximo logon.
    caminho = tmp_path / "overlay.json"
    overlay_preferencias.definir_ligado(True, caminho)
    vistos = []
    overlay_controle.desligar(
        caminho, fechar=lambda: vistos.append(overlay_preferencias.ligado(caminho)) or True
    )
    assert vistos == [False]
    assert overlay_preferencias.ligado(caminho) is False
