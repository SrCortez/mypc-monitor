import sys

import pytest

from mypc_monitor import foco


class ApiFalsa:
    def __init__(self, janela=1234, pid=42, caminho=r"C:\Programas\Claude\claude.exe"):
        self.janela, self.pid, self.caminho = janela, pid, caminho

    def janela_da_frente(self):
        return self.janela

    def pid_da_janela(self, janela):
        assert janela == self.janela
        return self.pid

    def caminho_do_processo(self, pid):
        assert pid == self.pid
        return self.caminho


def test_nome_do_caminho_tira_pasta_e_extensao():
    assert foco.nome_do_caminho(r"C:\x\Programa Exemplo.exe") == "Programa Exemplo"
    assert foco.nome_do_caminho(r"\device\harddiskvolume4\x\chrome.EXE") == "chrome"


def test_nome_do_caminho_sem_exe_fica_como_esta():
    assert foco.nome_do_caminho("Spooler") == "Spooler"


def test_le_o_nome_do_programa_na_frente():
    assert foco.LeitorFoco(api=ApiFalsa()).ler() == "claude"


def test_sem_janela_na_frente_e_none():
    # Tela bloqueada ou area de trabalho: lido, e nada na frente.
    assert foco.LeitorFoco(api=ApiFalsa(janela=None)).ler() is None


def test_janela_sem_processo_e_none():
    assert foco.LeitorFoco(api=ApiFalsa(pid=0)).ler() is None


def test_processo_que_nao_deixa_ler_o_caminho_e_none():
    assert foco.LeitorFoco(api=ApiFalsa(caminho=None)).ler() is None


def test_tela_bloqueada_e_none_e_nao_lockapp():
    # Caminho real do LockApp.exe nesta maquina: a tela de bloqueio tem janela
    # e processo, mas nao e' programa do usuario. Gravava `LockApp` em 1.791
    # amostras (~2,5 h) -- auditoria 2-fontes, M1.
    caminho = r"C:\Windows\SystemApps\Microsoft.LockApp_cw5n1h2txyewy\LockApp.exe"
    assert foco.LeitorFoco(api=ApiFalsa(caminho=caminho)).ler() is None
    assert foco.LeitorFoco(api=ApiFalsa(caminho=caminho.lower())).ler() is None


def test_falha_inesperada_da_api_sobe():
    class ApiQuebrada(ApiFalsa):
        def janela_da_frente(self):
            raise OSError("user32 indisponivel")

    with pytest.raises(OSError):
        foco.LeitorFoco(api=ApiQuebrada()).ler()


@pytest.mark.skipif(sys.platform != "win32", reason="API do Windows")
def test_api_real_desta_maquina_devolve_nome_ou_none():
    # Rodado nesta maquina de verdade: prova que os `restype`/`argtypes`
    # declarados funcionam em 64 bits. O programa na frente muda, entao so' o
    # tipo e' afirmado.
    nome = foco.LeitorFoco().ler()
    assert nome is None or (isinstance(nome, str) and nome != "")
