"""Janela unica (spec 2026-10-23 §6): abrir de novo traz a janela que ja esta
aberta, em vez de abrir uma segunda.

O cliente (`pedir_para_a_existente`) roda num SUBPROCESSO de verdade nestes
testes: ele usa as esperas bloqueantes do `QLocalSocket`, e no mesmo thread que
o servidor elas travariam o laco de eventos de que o servidor precisa para
responder. O pai bombeia eventos com prazo enquanto o filho roda -- nada aqui
espera sem limite. Cada teste usa um nome de canal proprio (uuid), para nunca
falar com a janela de verdade que pode estar aberta nesta maquina.
"""

import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from PyQt6.QtCore import QCoreApplication, Qt
from PyQt6.QtNetwork import QLocalServer

import monitor
from mypc_monitor.gui import janela_unica


RAIZ = Path(__file__).resolve().parent.parent
DETACHED_PROCESS = 0x00000008  # sem console, sys.stdout/stderr ficam None


def _nome():
    return f"MyPCMonitorJanelaTeste-{uuid.uuid4().hex}"


def _bombear_ate(condicao, prazo_s):
    fim = time.monotonic() + prazo_s
    while time.monotonic() < fim:
        QCoreApplication.processEvents()
        if condicao():
            return True
        time.sleep(0.01)
    QCoreApplication.processEvents()
    return condicao()


def _pedir_em_subprocesso(nome, tmp_path, espera_ms=3000):
    """Roda `pedir_para_a_existente` noutro processo, bombeando os eventos
    deste enquanto isso. Devolve (resultado, segundos que o filho levou)."""
    saida = tmp_path / f"pedido-{uuid.uuid4().hex}.txt"
    codigo = (
        "import sys, time, pathlib; "
        f"sys.path.insert(0, r'{RAIZ}'); "
        "from mypc_monitor.gui import janela_unica as j; "
        "t = time.monotonic(); "
        f"r = j.pedir_para_a_existente({nome!r}, espera_ms={espera_ms}); "
        f"pathlib.Path(r'{saida}').write_text(repr(r) + ' ' + repr(time.monotonic() - t))"
    )
    filho = subprocess.Popen([sys.executable, "-c", codigo], cwd=str(RAIZ))
    try:
        assert _bombear_ate(lambda: filho.poll() is not None, 20), "o filho pendurou"
    finally:
        if filho.poll() is None:
            filho.kill()
    assert filho.returncode == 0
    resultado, segundos = saida.read_text().split()
    return resultado == "True", float(segundos)


class JanelaFalsa:
    def __init__(self, minimizada=False, estado=None):
        if estado is None:
            estado = Qt.WindowState.WindowMinimized if minimizada else Qt.WindowState.WindowNoState
        self.estado = estado
        self.chamadas = []

    def isMinimized(self):
        return bool(self.estado & Qt.WindowState.WindowMinimized)

    def windowState(self):
        return self.estado

    def setWindowState(self, estado):
        self.chamadas.append("setWindowState")
        self.estado = estado

    def showNormal(self):
        # Como o Qt de verdade: showNormal LIMPA o maximizado.
        self.chamadas.append("showNormal")
        self.estado = Qt.WindowState.WindowNoState

    def raise_(self):
        self.chamadas.append("raise_")

    def activateWindow(self):
        self.chamadas.append("activateWindow")

    def winId(self):
        return 4242


# --- o cliente ---------------------------------------------------------------

def test_sem_servidor_devolve_false_dentro_do_prazo():
    inicio = time.monotonic()
    assert janela_unica.pedir_para_a_existente(_nome(), espera_ms=800) is False
    assert time.monotonic() - inicio < 0.8 + 0.5


def test_prazo_padrao_cobre_a_montagem_da_janela():
    """A `Janela` leva ~1,3 s para montar (medido em 23/10/2026); com 1,5 s
    uma segunda abertura nesse intervalo estourava o prazo e abria outra.
    Sem dona o connect falha na hora, entao o prazo so' custa com dona lenta
    ou travada (3 s por abertura com uma travada, aceito)."""
    import inspect

    padrao = inspect.signature(janela_unica.pedir_para_a_existente).parameters["espera_ms"].default
    assert padrao == 3000


def test_sem_servidor_nao_espera_o_prazo():
    """O prazo maior nao pode virar espera para quem abre sem dona."""
    inicio = time.monotonic()
    assert janela_unica.pedir_para_a_existente(_nome()) is False
    assert time.monotonic() - inicio < 0.5


def test_servidor_que_aceita_e_nao_responde_nao_pendura(tmp_path):
    nome = _nome()
    mudo = QLocalServer()
    assert mudo.listen(nome)
    try:
        resultado, segundos = _pedir_em_subprocesso(nome, tmp_path, espera_ms=700)
    finally:
        mudo.close()
    assert resultado is False
    assert segundos < 0.7 + 0.5


def test_com_servidor_devolve_true_e_traz_a_janela_uma_vez(tmp_path):
    nome = _nome()
    trazidas = []
    servidor = janela_unica.ServidorDaJanela(
        JanelaFalsa(), nome=nome, trazer=lambda janela: trazidas.append(janela)
    )
    try:
        assert servidor.escutando
        resultado, _segundos = _pedir_em_subprocesso(nome, tmp_path)
        _bombear_ate(lambda: False, 0.2)  # nenhum "mostrar" atrasado
    finally:
        servidor.fechar()
    assert resultado is True
    assert len(trazidas) == 1


def test_o_dono_manda_o_proprio_pid_antes_de_tudo(tmp_path):
    """O pedinte precisa do PID para o `AllowSetForegroundWindow`: sem ele o
    Windows so' pisca a janela na barra de tarefas."""
    nome = _nome()
    pids = []
    original = janela_unica._permitir_primeiro_plano
    servidor = janela_unica.ServidorDaJanela(JanelaFalsa(), nome=nome, trazer=lambda _j: None)
    try:
        # O cliente roda aqui mesmo, num thread, so' para capturar o PID que
        # chegou a ele (num subprocesso o espiao nao seria visivel).
        import threading

        janela_unica._permitir_primeiro_plano = pids.append
        resultado = []
        fio = threading.Thread(
            target=lambda: resultado.append(janela_unica.pedir_para_a_existente(nome)),
            daemon=True,
        )
        fio.start()
        assert _bombear_ate(lambda: not fio.is_alive(), 10)
    finally:
        janela_unica._permitir_primeiro_plano = original
        servidor.fechar()
    assert resultado == [True]
    assert pids == [os.getpid()]


# --- o servidor --------------------------------------------------------------

def test_nome_preso_de_servidor_morto_e_liberado_e_o_novo_escuta(tmp_path):
    nome = _nome()
    codigo = (
        "import sys, time; "
        "from PyQt6.QtCore import QCoreApplication; "
        "from PyQt6.QtNetwork import QLocalServer; "
        "a = QCoreApplication([]); s = QLocalServer(); "
        f"ok = s.listen({nome!r}); print('ouvindo' if ok else 'falhou', flush=True); "
        "time.sleep(60)"
    )
    morto = subprocess.Popen([sys.executable, "-c", codigo], stdout=subprocess.PIPE, text=True)
    try:
        assert morto.stdout.readline().strip() == "ouvindo"
    finally:
        morto.kill()
        morto.wait(10)

    trazidas = []
    servidor = janela_unica.ServidorDaJanela(
        JanelaFalsa(), nome=nome, trazer=lambda janela: trazidas.append(janela)
    )
    try:
        assert servidor.escutando
        resultado, _segundos = _pedir_em_subprocesso(nome, tmp_path)
    finally:
        servidor.fechar()
    assert resultado is True
    assert len(trazidas) == 1


def test_removeserver_roda_antes_do_listen(monkeypatch):
    """No Windows um canal com o nome de um dono morto nao segura o `listen`
    (o pipe some com o processo), mas no Unix o arquivo do socket sobra. A
    ordem e' o contrato: limpar antes de escutar."""
    ordem = []

    class ServidorEspiao(QLocalServer):
        @staticmethod
        def removeServer(nome):
            ordem.append(("removeServer", nome))
            return True

        def listen(self, nome):
            ordem.append(("listen", nome))
            return super().listen(nome)

        def setSocketOptions(self, opcoes):
            ordem.append(("setSocketOptions", opcoes))
            return super().setSocketOptions(opcoes)

    monkeypatch.setattr(janela_unica, "QLocalServer", ServidorEspiao)
    nome = _nome()
    servidor = janela_unica.ServidorDaJanela(JanelaFalsa(), nome=nome, trazer=lambda _j: None)
    servidor.fechar()
    assert [passo for passo, _ in ordem] == ["removeServer", "setSocketOptions", "listen"]
    assert ordem[0] == ("removeServer", nome)
    assert ordem[2] == ("listen", nome)


def test_canal_so_aceita_o_proprio_usuario():
    """O DACL padrao do pipe deixa Administradores e SYSTEM entrarem;
    `UserAccessOption` deixa so' o usuario (o mesmo SID, elevado ou nao)."""
    servidor = janela_unica.ServidorDaJanela(JanelaFalsa(), nome=_nome(), trazer=lambda _j: None)
    try:
        assert servidor.escutando
        assert servidor._servidor.socketOptions() == QLocalServer.SocketOption.UserAccessOption
    finally:
        servidor.fechar()


def test_trazer_para_frente_restaura_a_minimizada_e_ativa():
    janela = JanelaFalsa(minimizada=True)
    hwnds = []
    janela_unica.trazer_para_frente(janela, set_foreground=hwnds.append)
    assert janela.chamadas == ["setWindowState", "raise_", "activateWindow"]
    assert not janela.isMinimized()
    assert janela.estado & Qt.WindowState.WindowActive
    assert hwnds == [4242]


def test_maximizada_e_minimizada_volta_maximizada():
    """`showNormal` limparia o maximizado: a janela voltaria em tamanho normal."""
    janela = JanelaFalsa(
        estado=Qt.WindowState.WindowMinimized | Qt.WindowState.WindowMaximized
    )
    janela_unica.trazer_para_frente(janela, set_foreground=lambda _h: None)
    assert "showNormal" not in janela.chamadas
    assert not janela.isMinimized()
    assert janela.estado & Qt.WindowState.WindowMaximized


def test_trazer_para_frente_nao_mexe_no_tamanho_da_que_nao_esta_minimizada():
    """`showNormal` numa janela maximizada a desmaximizaria."""
    janela = JanelaFalsa(minimizada=False)
    janela_unica.trazer_para_frente(janela, set_foreground=lambda _h: None)
    assert janela.chamadas == ["raise_", "activateWindow"]


def test_falha_ao_trazer_nao_derruba_o_servidor(tmp_path):
    """Um slot do PyQt6 que lanca aborta o processo inteiro: a janela de
    verdade morreria porque alguem abriu o programa de novo."""
    nome = _nome()

    def explode(_janela):
        raise RuntimeError("falha de teste")

    servidor = janela_unica.ServidorDaJanela(JanelaFalsa(), nome=nome, trazer=explode)
    try:
        resultado, _segundos = _pedir_em_subprocesso(nome, tmp_path)
    finally:
        servidor.fechar()
    assert resultado is True  # o dono esta vivo e respondeu; a segunda nao abre


# --- cmd_interface -----------------------------------------------------------

def test_cmd_interface_com_janela_existente_nao_constroi_janela():
    def nao_construir():
        raise AssertionError("construiu a Janela com outra ja aberta")

    codigo = monitor.cmd_interface(
        None, pedir=lambda: True, construir_janela=nao_construir
    )
    assert codigo == 0


def test_cmd_interface_escuta_antes_de_construir_a_janela():
    """A `Janela` leva segundos para montar (banco, abas). Se o servidor so'
    escutasse depois, uma segunda abertura nesse intervalo nao acharia dona e
    abriria outra janela. Escutando antes, o pedido espera no pipe ate' o
    `exec()` e e' atendido pela janela ja pronta."""
    ordem = []

    class ServidorFalso:
        def __init__(self):
            ordem.append("servidor")
            self.janela = None

        def fechar(self):
            ordem.append("fechar")

    class AppFalsa:
        def exec(self):
            ordem.append(("exec", servidores[0].janela))
            return 7

    class JanelaDeTeste:
        def show(self):
            ordem.append("show")

    servidores = []
    janela = JanelaDeTeste()

    def criar_servidor():
        servidores.append(ServidorFalso())
        return servidores[0]

    def construir():
        ordem.append("janela")
        return janela

    codigo = monitor.cmd_interface(
        None,
        pedir=lambda: False,
        construir_janela=construir,
        criar_aplicacao=AppFalsa,
        criar_servidor=criar_servidor,
    )
    assert codigo == 7
    assert ordem == ["servidor", "janela", "show", ("exec", janela), "fechar"]


def test_servidor_sem_janela_ainda_nao_derruba_e_atende_depois(tmp_path):
    """Criado antes da `Janela`, o servidor recebe a referencia depois."""
    nome = _nome()
    trazidas = []
    servidor = janela_unica.ServidorDaJanela(None, nome=nome, trazer=trazidas.append)
    try:
        janela = JanelaFalsa()
        servidor.janela = janela
        resultado, _segundos = _pedir_em_subprocesso(nome, tmp_path)
    finally:
        servidor.fechar()
    assert resultado is True
    assert trazidas == [janela]


def test_dona_travada_que_escuta_sem_laco_de_eventos_da_false_no_prazo(tmp_path):
    """Medido pela revisao: enquanto uma dona travada vive, TODO pedido cai
    nela (8 de 8). O pedinte tem de devolver False dentro do prazo, e quem
    chamou abre outra janela -- e o comportamento aceito (spec §6)."""
    nome = _nome()
    codigo = (
        "import sys, time; "
        f"sys.path.insert(0, r'{RAIZ}'); "
        "from PyQt6.QtCore import QCoreApplication; "
        "from mypc_monitor.gui import janela_unica as j; "
        "a = QCoreApplication([]); "
        f"s = j.ServidorDaJanela(None, nome={nome!r}, trazer=lambda _j: None); "
        "print('ouvindo' if s.escutando else 'falhou', flush=True); "
        "time.sleep(60)"  # travada: nunca roda o laco de eventos
    )
    travada = subprocess.Popen([sys.executable, "-c", codigo], stdout=subprocess.PIPE, text=True)
    try:
        assert travada.stdout.readline().strip() == "ouvindo"
        resultados = [
            _pedir_em_subprocesso(nome, tmp_path, espera_ms=600) for _ in range(3)
        ]
    finally:
        travada.kill()
        travada.wait(10)
    for resultado, segundos in resultados:
        assert resultado is False
        assert segundos < 0.6 + 0.5


def test_segundo_processo_sob_pythonw_sai_com_zero_sem_escrever(tmp_path):
    """O cenario real: o atalho roda `pythonw.exe`, sem console, entao
    `sys.stdout` e' None. O segundo processo tem de sair com 0, sem janela e
    sem tentar escrever. Sem canos de proposito (dariam handles validos)."""
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.exists():
        pytest.skip("pythonw.exe nao encontrado")

    nome = _nome()
    trazidas = []
    servidor = janela_unica.ServidorDaJanela(
        JanelaFalsa(), nome=nome, trazer=lambda janela: trazidas.append(janela)
    )
    marcador = tmp_path / "segundo.txt"
    codigo = (
        "import sys, pathlib; "
        f"sys.path.insert(0, r'{RAIZ}'); "
        "import monitor; from mypc_monitor.gui import janela_unica; "
        f"janela_unica.NOME = {nome!r}; "
        "r = monitor.main(['interface']); "
        "from PyQt6.QtWidgets import QApplication; "
        f"pathlib.Path(r'{marcador}').write_text("
        "repr(r) + ' ' + repr(sys.stdout) + ' ' + repr(QApplication.instance()))"
    )
    filho = subprocess.Popen(
        [str(pythonw), "-c", codigo], cwd=str(RAIZ), creationflags=DETACHED_PROCESS
    )
    try:
        assert _bombear_ate(lambda: filho.poll() is not None, 20), "o segundo pendurou"
    finally:
        if filho.poll() is None:
            filho.kill()
        servidor.fechar()
    assert filho.returncode == 0
    # codigo de saida 0, sem console, e nenhuma QApplication criada (sem janela)
    assert marcador.read_text() == "0 None None"
    assert len(trazidas) == 1
