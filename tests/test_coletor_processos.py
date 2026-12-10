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


def sensores_ok(_url=None):
    return {"cpu_temp": 62.0}, ""


LEITURA = {
    "cpu": [("chrome", 15.0)],
    "memoria": [("claude", 2263.0)],
    "gpu": [("ffmpeg", 90.0)],
}


class LeitorProcessosFalso:
    def __init__(self, leituras=None, erros=None, lanca=False):
        self.leituras = list(leituras) if leituras is not None else [LEITURA]
        self.erros = list(erros) if erros is not None else [None]
        self.lanca = lanca
        self.ultimo_erro = None
        self.chamadas = []

    def ler(self, n=2):
        self.chamadas.append(n)
        if self.lanca:
            raise RuntimeError("PDH indisponivel")
        indice = len(self.chamadas) - 1
        self.ultimo_erro = self.erros[min(indice, len(self.erros) - 1)]
        return self.leituras[min(indice, len(self.leituras) - 1)]


def montar(conexao, leitor, avisos=None):
    relogio = {"agora": 1000.0}

    def agora():
        valor = relogio["agora"]
        relogio["agora"] += 5.0
        return valor

    coletor = Coletor(
        conexao,
        ler_sensores=sensores_ok,
        leitor_maquina=MaquinaFalsa(),
        relogio=agora,
        avisar=(avisos.append if avisos is not None else None),
        ler_eventos=lambda desde=None: [],
        ler_ocioso=lambda: 1.0,
        leitor_processos=leitor,
    )
    return coletor


def test_grava_os_processos_no_mesmo_instante_da_amostra(conexao):
    coletor = montar(conexao, LeitorProcessosFalso())
    assert coletor.uma_amostra() is True
    lidos = banco.ler_processos(conexao, 0, 2000)
    assert list(lidos) == [1000.0]
    assert banco.ler_intervalo(conexao, 0, 2000)[0]["timestamp"] == 1000.0
    assert lidos[1000.0]["cpu"] == [("chrome", pytest.approx(15.0))]


def test_pede_o_top_5(conexao):
    leitor = LeitorProcessosFalso()
    montar(conexao, leitor).uma_amostra()
    assert leitor.chamadas == [5]


def test_leitor_que_lanca_nao_impede_a_amostra_de_sensores(conexao):
    coletor = montar(conexao, LeitorProcessosFalso(lanca=True))
    assert coletor.uma_amostra() is True
    assert len(banco.ler_intervalo(conexao, 0, 2000)) == 1


def test_aviso_de_falha_dos_processos_so_apos_12_falhas_seguidas(conexao):
    # Emenda de 16/09/2026: a matriz de CPU devolve PDH_INVALID_DATA de vez em
    # quando (1 em 600 leituras medido), e a regra antiga de "aviso so na
    # transicao" transformava cada falha ISOLADA num par aviso/recuperacao no
    # log. O aviso de leitura agora so sai depois de 12 falhas SEGUIDAS (um
    # minuto do laco de 5 s) -- e continua saindo uma unica vez, mesmo que as
    # falhas continuem alem da decima segunda.
    avisos = []
    coletor = montar(conexao, LeitorProcessosFalso(erros=["sem Process V2"]), avisos)
    for _ in range(20):
        coletor.uma_amostra()
    assert len([a for a in avisos if "ler os processos" in a]) == 1


def test_onze_falhas_seguidas_mais_uma_leitura_limpa_nao_avisa(conexao):
    # Uma falha isolada -- mesmo repetida onze vezes seguidas, uma a menos que
    # o limiar -- nao pode gerar aviso nenhum se a leitura seguinte vier limpa.
    avisos = []
    erros = ["falhou"] * 11 + [None]
    coletor = montar(conexao, LeitorProcessosFalso(erros=erros), avisos)
    for _ in range(12):
        coletor.uma_amostra()
    assert not any("ler os processos" in a for a in avisos)


def test_leitura_limpa_zera_o_contador_de_falhas(conexao):
    # 11 falhas, uma leitura limpa, mais 11 falhas: sao 22 falhas no total,
    # mas nunca 12 SEGUIDAS. Se a leitura limpa nao zerasse o contador, a 12a
    # falha acumulada (a primeira do segundo bloco) geraria o aviso.
    avisos = []
    erros = ["falhou"] * 11 + [None] + ["falhou"] * 11
    coletor = montar(conexao, LeitorProcessosFalso(erros=erros), avisos)
    for _ in range(23):
        coletor.uma_amostra()
    assert not any("ler os processos" in a for a in avisos)


def test_doze_excecoes_seguidas_de_ler_avisam_uma_vez(conexao):
    # `ler` LANCAR tambem conta como falha de leitura -- e so o `ultimo_erro`
    # preenchido estava coberto. Doze excecoes seguidas: um aviso, e a mensagem
    # carrega a causa da excecao.
    avisos = []
    coletor = montar(conexao, LeitorProcessosFalso(lanca=True), avisos)
    for _ in range(11):
        coletor.uma_amostra()
    assert not any("ler os processos" in a for a in avisos)
    for _ in range(9):
        coletor.uma_amostra()
    leitura = [a for a in avisos if "ler os processos" in a]
    assert len(leitura) == 1
    assert "PDH indisponivel" in leitura[0]


def test_leitura_parcial_grava_o_que_foi_medido(conexao):
    # `ler` NAO lanca e devolve um `ultimo_erro` preenchido -- so a GPU falhou,
    # em toda amostra. O aviso de leitura so sai na 12a falha SEGUIDA, mas cpu
    # e memoria, que vieram validas, nao podem ser descartadas junto com a
    # gpu em NENHUMA das doze amostras.
    avisos = []
    parcial = {
        "cpu": [("chrome", 15.0)],
        "memoria": [("claude", 2263.0)],
        "gpu": None,
    }
    leitor = LeitorProcessosFalso(leituras=[parcial], erros=["gpu: falhou"])
    coletor = montar(conexao, leitor, avisos)
    for _ in range(12):
        assert coletor.uma_amostra() is True
    assert len([a for a in avisos if "ler os processos" in a]) == 1
    lidos = banco.ler_processos(conexao, 0, 2000)
    assert len(lidos) == 12
    for _instante, leitura in lidos.items():
        assert leitura["cpu"] == [("chrome", pytest.approx(15.0))]
        assert leitura["memoria"] == [("claude", pytest.approx(2263.0))]
        assert leitura["gpu"] is None


def test_avisa_quando_os_processos_voltam(conexao):
    avisos = []
    erros = ["falhou"] * 12 + [None]
    leitor = LeitorProcessosFalso(erros=erros)
    coletor = montar(conexao, leitor, avisos)
    for _ in range(13):
        coletor.uma_amostra()
    assert len([a for a in avisos if "nao consegui ler os processos" in a]) == 1
    assert len([a for a in avisos if "voltei a conseguir ler os processos" in a]) == 1


def test_semeadura_nao_e_falha(conexao):
    # A primeira leitura do leitor real devolve `None` nas tres metricas sem
    # erro nenhum. Isso nao pode virar aviso -- e o banco tem de registrar que
    # nada foi medido naquele instante.
    avisos = []
    semeando = {"cpu": None, "memoria": None, "gpu": None}
    coletor = montar(conexao, LeitorProcessosFalso(leituras=[semeando]), avisos)
    coletor.uma_amostra()
    assert not any("processos" in a for a in avisos)
    assert conexao.execute(
        "SELECT medidas FROM processos_leituras"
    ).fetchall() == [(0,)]


def test_falha_ao_gravar_processos_avisa_como_gravacao_nao_como_leitura(conexao, monkeypatch):
    def gravar_processos_quebrado(*_args, **_kwargs):
        raise RuntimeError("disco fora do ar")

    monkeypatch.setattr(banco, "gravar_processos", gravar_processos_quebrado)
    avisos = []
    coletor = montar(conexao, LeitorProcessosFalso(), avisos)
    assert coletor.uma_amostra() is True
    assert any("gravar os processos" in a for a in avisos)
    assert not any("ler os processos" in a for a in avisos)


def test_avisa_quando_a_gravacao_dos_processos_volta(conexao, monkeypatch):
    chamadas = {"n": 0}
    original = banco.gravar_processos

    def gravar_processos_instavel(*args, **kwargs):
        chamadas["n"] += 1
        if chamadas["n"] <= 2:
            raise RuntimeError("disco fora do ar")
        return original(*args, **kwargs)

    monkeypatch.setattr(banco, "gravar_processos", gravar_processos_instavel)
    avisos = []
    coletor = montar(conexao, LeitorProcessosFalso(), avisos)
    for _ in range(3):
        coletor.uma_amostra()
    avisos_gravacao = [a for a in avisos if "gravar os processos" in a]
    assert len([a for a in avisos_gravacao if "nao consegui" in a]) == 1
    assert len([a for a in avisos_gravacao if "voltei" in a]) == 1


def test_sem_amostra_de_sensores_gravada_nao_grava_processos(conexao, monkeypatch):
    def gravar_quebrado(*_args, **_kwargs):
        raise RuntimeError("disco fora do ar")

    monkeypatch.setattr(banco, "gravar", gravar_quebrado)
    leitor = LeitorProcessosFalso()
    assert montar(conexao, leitor).uma_amostra() is False
    assert leitor.chamadas == []
