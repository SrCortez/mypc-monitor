import pytest

from mypc_monitor import banco
from mypc_monitor.coletor import Coletor


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


class MaquinaFalsa:
    def ler(self):
        return {"cpu_uso": 40.0}


class ProcessosParados:
    ultimo_erro = None

    def ler(self, n=2):
        return {"cpu": None, "memoria": None, "gpu": None}


class LeitorFocoFalso:
    def __init__(self, respostas=("claude",), lanca=False):
        self.respostas = list(respostas)
        self.lanca = lanca
        self.chamadas = 0

    def ler(self):
        self.chamadas += 1
        if self.lanca:
            raise OSError("user32 indisponivel")
        return self.respostas[min(self.chamadas - 1, len(self.respostas) - 1)]


def montar(conexao, leitor, avisos=None):
    relogio = {"agora": 1000.0}

    def agora():
        valor = relogio["agora"]
        relogio["agora"] += 5.0
        return valor

    return Coletor(
        conexao,
        ler_sensores=lambda _url=None: ({"cpu_temp": 62.0}, ""),
        leitor_maquina=MaquinaFalsa(),
        relogio=agora,
        avisar=(avisos.append if avisos is not None else None),
        ler_eventos=lambda desde=None: [],
        ler_ocioso=lambda: 1.0,
        leitor_processos=ProcessosParados(),
        leitor_foco=leitor,
    )


def test_grava_o_foco_no_mesmo_instante_da_amostra(conexao):
    coletor = montar(conexao, LeitorFocoFalso(["claude"]))
    assert coletor.uma_amostra() is True
    assert banco.ler_foco(conexao, 0, 2000) == [(1000.0, "claude")]
    assert banco.ler_intervalo(conexao, 0, 2000)[0]["timestamp"] == 1000.0


def test_nada_na_frente_grava_nulo(conexao):
    montar(conexao, LeitorFocoFalso([None])).uma_amostra()
    assert banco.ler_foco(conexao, 0, 2000) == [(1000.0, None)]


def test_leitura_que_lanca_nao_grava_e_nao_impede_a_amostra(conexao):
    coletor = montar(conexao, LeitorFocoFalso(lanca=True))
    assert coletor.uma_amostra() is True
    assert banco.ler_foco(conexao, 0, 2000) == []
    assert len(banco.ler_intervalo(conexao, 0, 2000)) == 1


def test_falha_de_leitura_avisa_uma_vez_e_avisa_a_volta(conexao):
    avisos = []
    leitor = LeitorFocoFalso(lanca=True)
    coletor = montar(conexao, leitor, avisos)
    for _ in range(5):
        coletor.uma_amostra()
    leitor.lanca = False
    coletor.uma_amostra()
    assert len([a for a in avisos if "nao consegui ler o programa em primeiro plano" in a]) == 1
    assert len([a for a in avisos if "voltei a conseguir ler o programa em primeiro plano" in a]) == 1


def test_falha_ao_gravar_avisa_como_gravacao(conexao, monkeypatch):
    avisos = []

    def quebrado(*_args):
        raise RuntimeError("disco fora do ar")

    monkeypatch.setattr(banco, "gravar_foco", quebrado)
    coletor = montar(conexao, LeitorFocoFalso(["claude"]), avisos)
    for _ in range(3):
        coletor.uma_amostra()
    gravacao = [a for a in avisos if "nao consegui gravar o programa em primeiro plano" in a]
    assert len(gravacao) == 1
    assert "disco fora do ar" in gravacao[0]
    assert not any("ler o programa em primeiro plano" in a for a in avisos)


def test_sem_amostra_de_sensores_gravada_nao_grava_foco(conexao, monkeypatch):
    def quebrado(*_args):
        raise RuntimeError("disco fora do ar")

    monkeypatch.setattr(banco, "gravar", quebrado)
    leitor = LeitorFocoFalso(["claude"])
    assert montar(conexao, leitor).uma_amostra() is False
    assert leitor.chamadas == 0
