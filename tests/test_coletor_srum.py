import pytest

from mypc_monitor import banco
from mypc_monitor.coletor import (
    IMPORTA_SRUM_A_CADA_S, IMPORTACAO_SRUM_MORTA_S, Coletor, deve_importar_srum,
)


def ultima(estado, inicio):
    return {"inicio": inicio, "fim": None, "estado": estado,
            "etapa": None, "motivo": None, "horas": None}


def test_nunca_importou_dispara():
    assert deve_importar_srum(None, 1000.0) is True


def test_ok_recente_nao_dispara_e_ok_de_um_dia_dispara():
    assert deve_importar_srum(ultima("ok", 0.0), IMPORTA_SRUM_A_CADA_S - 1) is False
    assert deve_importar_srum(ultima("ok", 0.0), IMPORTA_SRUM_A_CADA_S) is True


def test_quarentena_espera_o_dia_tambem():
    # Tentar de novo a cada hora uma copia que exige admin encheria a tabela.
    assert deve_importar_srum(ultima("quarentena", 0.0), 3600.0) is False


def test_rodando_recente_nao_dispara_e_rodando_morto_dispara():
    assert deve_importar_srum(ultima("rodando", 0.0), IMPORTACAO_SRUM_MORTA_S - 1) is False
    assert deve_importar_srum(ultima("rodando", 0.0), IMPORTACAO_SRUM_MORTA_S) is True


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


class Nada:
    ultimo_erro = None

    def ler(self, n=2):
        return {"cpu": None, "memoria": None, "gpu": None}


class FocoNada:
    def ler(self):
        return None


class MaquinaFalsa:
    def ler(self):
        return {"cpu_uso": 1.0}


def montar(conexao, lancar, avisos=None, inicio=1000.0):
    relogio = {"agora": inicio}

    def agora():
        valor = relogio["agora"]
        relogio["agora"] += 5.0
        return valor

    coletor = Coletor(
        conexao, ler_sensores=lambda _url=None: ({"cpu_temp": 60.0}, ""),
        leitor_maquina=MaquinaFalsa(), relogio=agora,
        avisar=(avisos.append if avisos is not None else None),
        ler_eventos=lambda desde=None: [], ler_ocioso=lambda: 1.0,
        leitor_processos=Nada(), leitor_foco=FocoNada(),
        lancar_importacao_srum=lancar,
    )
    return coletor, relogio


def test_primeira_amostra_dispara_uma_vez(conexao):
    disparos = []
    coletor, _ = montar(conexao, lambda: disparos.append(1))
    for _ in range(20):
        coletor.uma_amostra()
    assert len(disparos) == 1


def test_sem_lancador_nao_dispara_nada(conexao):
    coletor, _ = montar(conexao, None)
    assert coletor.uma_amostra() is True


def test_lancador_que_falha_avisa_uma_vez_e_nao_derruba_a_amostra(conexao):
    avisos = []

    def lancar():
        raise OSError("pythonw nao encontrado")

    coletor, relogio = montar(conexao, lancar, avisos)
    assert coletor.uma_amostra() is True
    relogio["agora"] += 3 * 3600
    coletor.uma_amostra()
    assert len([a for a in avisos if "nao consegui disparar a importacao do SRUM" in a]) == 1


def test_consulta_o_banco_no_maximo_de_hora_em_hora(conexao, monkeypatch):
    consultas = []
    original = banco.ultima_importacao_srum

    def contar(c):
        consultas.append(1)
        return original(c)

    monkeypatch.setattr(banco, "ultima_importacao_srum", contar)
    coletor, _ = montar(conexao, lambda: None)
    for _ in range(100):
        coletor.uma_amostra()
    assert len(consultas) == 1
