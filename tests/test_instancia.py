import subprocess
import sys
import uuid
from pathlib import Path

from mypc_monitor import instancia

RAIZ = Path(__file__).resolve().parent.parent


def _nome():
    # Nome proprio por teste: com o coletor de producao rodando a versao com
    # trava, o nome padrao estaria TOMADO nesta maquina.
    return f"Local\\MyPCMonitorTeste-{uuid.uuid4().hex}"


def test_nome_padrao_e_o_do_brief():
    assert instancia.NOME_MUTEX == "Local\\MyPCMonitorColetor"


def test_tomar_devolve_trava_e_a_segunda_vez_devolve_none():
    nome = _nome()
    trava = instancia.tomar(nome)
    try:
        assert trava is not None
        assert instancia.tomar(nome) is None
    finally:
        instancia.soltar(trava)


def test_soltar_libera_e_a_tentativa_recusada_nao_segura_a_trava():
    # Se `tomar` recusado nao fechasse o handle que o CreateMutexW devolve,
    # o mutex continuaria vivo depois de soltar a trava de verdade.
    nome = _nome()
    trava = instancia.tomar(nome)
    assert instancia.tomar(nome) is None
    instancia.soltar(trava)
    assert instancia.coletor_rodando(nome) is False
    outra = instancia.tomar(nome)
    assert outra is not None
    instancia.soltar(outra)


def test_coletor_rodando_enxerga_a_trava_sem_ficar_com_ela():
    nome = _nome()
    assert instancia.coletor_rodando(nome) is False
    trava = instancia.tomar(nome)
    try:
        assert instancia.coletor_rodando(nome) is True
        assert instancia.coletor_rodando(nome) is True
    finally:
        instancia.soltar(trava)
    # A consulta nao deixou handle aberto: soltando a trava, o mutex some.
    assert instancia.coletor_rodando(nome) is False


def test_trava_vale_entre_processos():
    nome = _nome()
    codigo = (
        "import sys; sys.path.insert(0, r'%s'); "
        "from mypc_monitor import instancia; "
        "t = instancia.tomar(r'%s'); print('ok' if t else 'nao', flush=True); "
        "sys.stdin.readline()"
    ) % (RAIZ, nome)
    filho = subprocess.Popen(
        [sys.executable, "-c", codigo], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert filho.stdout.readline().strip() == "ok"
        assert instancia.coletor_rodando(nome) is True
        assert instancia.tomar(nome) is None
    finally:
        filho.stdin.write("\n")
        filho.stdin.flush()
        filho.wait(10)
    assert instancia.coletor_rodando(nome) is False
