"""Coletor + picos de CPU (spec 2026-10-16): a CPU sem dono gravada em cada
leitura de processos e a foto de pico.

Os dubles seguem o padrao de `test_coletor_processos.py` (MaquinaFalsa,
sensores_ok, LeitorProcessosFalso, montar), com o que a foto precisa a mais:
`ultima_soma_cpu` e `maiores_instancias` opcionais no leitor, uma maquina e
sensores com valores escolhidos, e um relogio que aceita instantes explicitos.
"""

import pytest

from mypc_monitor import banco, picos
from mypc_monitor.coletor import Coletor


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


class MaquinaFalsa:
    def __init__(self, cpu_uso=40.0):
        self.cpu_uso = cpu_uso

    def ler(self):
        if self.cpu_uso is None:
            return {}
        return {"cpu_uso": self.cpu_uso}


def sensores_com(cpu_temp):
    def ler(_url=None):
        if cpu_temp is None:
            return None, "LHM fora do ar"
        return {"cpu_temp": cpu_temp}, ""
    return ler


sensores_ok = sensores_com(62.0)

LEITURA = {
    "cpu": [("chrome", 15.0)],
    "memoria": [("claude", 2263.0)],
    "gpu": [("ffmpeg", 90.0)],
}

MAIORES = [("python", 4242, 60.0), ("chrome", 1234, 20.0)]

SEM_ATRIBUTO = object()


class LeitorProcessosFalso:
    """`ultima_soma_cpu` e `maiores_instancias` so existem se pedidos: o
    duble antigo (sem eles) tem de continuar funcionando."""

    def __init__(self, soma=SEM_ATRIBUTO, maiores=SEM_ATRIBUTO):
        self.ultimo_erro = None
        self.chamadas = []
        self.chamadas_maiores = []
        if soma is not SEM_ATRIBUTO:
            self.ultima_soma_cpu = soma
        if maiores is not SEM_ATRIBUTO:
            self._maiores = maiores
            self.maiores_instancias = self._maiores_instancias

    def ler(self, n=2):
        self.chamadas.append(n)
        return LEITURA

    def _maiores_instancias(self, n):
        self.chamadas_maiores.append(n)
        return self._maiores


def descrever_falso(pid):
    return ("explorer", f"script-{pid}.py")


def montar(conexao, leitor, avisos=None, cpu_uso=40.0, cpu_temp=62.0,
           instantes=None, gatilho=None, descrever=descrever_falso):
    """`instantes`: lista de instantes, um por amostra; sem ela, 1000 + 5 s
    por amostra, como em `test_coletor_processos.py`."""
    relogio = {"agora": 1000.0, "fila": list(instantes) if instantes else None}

    def agora():
        if relogio["fila"] is not None:
            return relogio["fila"].pop(0)
        valor = relogio["agora"]
        relogio["agora"] += 5.0
        return valor

    return Coletor(
        conexao,
        ler_sensores=sensores_com(cpu_temp),
        leitor_maquina=MaquinaFalsa(cpu_uso),
        relogio=agora,
        avisar=(avisos.append if avisos is not None else None),
        ler_eventos=lambda desde=None: [],
        ler_ocioso=lambda: 1.0,
        leitor_processos=leitor,
        gatilho_de_pico=gatilho,
        descrever_processo=descrever,
    )


def sem_dono_gravado(conexao):
    return [
        valor for (valor,) in conexao.execute(
            "SELECT cpu_sem_dono FROM processos_leituras ORDER BY timestamp"
        )
    ]


# --- CPU sem dono ---------------------------------------------------------


def test_cpu_sem_dono_e_o_uso_menos_a_soma_dos_processos(conexao):
    montar(conexao, LeitorProcessosFalso(soma=25.0), cpu_uso=40.0).uma_amostra()
    # fator 10: 15,0% gravado como 150
    assert sem_dono_gravado(conexao) == [150]


def test_leitor_sem_soma_grava_cpu_sem_dono_nula(conexao):
    montar(conexao, LeitorProcessosFalso(), cpu_uso=40.0).uma_amostra()
    assert sem_dono_gravado(conexao) == [None]


def test_soma_none_grava_cpu_sem_dono_nula(conexao):
    montar(conexao, LeitorProcessosFalso(soma=None), cpu_uso=40.0).uma_amostra()
    assert sem_dono_gravado(conexao) == [None]


def test_cpu_uso_ausente_grava_cpu_sem_dono_nula(conexao):
    montar(conexao, LeitorProcessosFalso(soma=25.0), cpu_uso=None).uma_amostra()
    assert sem_dono_gravado(conexao) == [None]


def test_soma_maior_que_o_uso_grava_zero_e_nao_negativo(conexao):
    montar(conexao, LeitorProcessosFalso(soma=50.0), cpu_uso=40.0).uma_amostra()
    assert sem_dono_gravado(conexao) == [0]


def test_soma_zero_e_medida_nao_ausencia(conexao):
    # Regra 1: soma 0,0 e' "nenhum processo consumiu", nao "nao medimos".
    montar(conexao, LeitorProcessosFalso(soma=0.0), cpu_uso=40.0).uma_amostra()
    assert sem_dono_gravado(conexao) == [400]


# --- Foto de pico ---------------------------------------------------------


def test_foto_por_cpu(conexao):
    leitor = LeitorProcessosFalso(soma=80.0, maiores=MAIORES)
    coletor = montar(conexao, leitor, cpu_uso=95.0, cpu_temp=62.0)
    assert coletor.uma_amostra() is True
    fotos = banco.ler_picos(conexao, 0, 2000)
    assert len(fotos) == 1
    foto = fotos[0]
    assert foto["timestamp"] == 1000.0
    assert foto["motivo"] == picos.MOTIVO_CPU
    assert foto["cpu_uso"] == pytest.approx(95.0)
    assert foto["cpu_temp"] == pytest.approx(62.0)
    assert foto["cpu_sem_dono"] == pytest.approx(15.0)
    assert sem_dono_gravado(conexao) == [150]
    assert foto["processos"] == [
        {"nome": "python", "pid": 4242, "pai": "explorer",
         "cpu": pytest.approx(60.0), "alvo": "script-4242.py"},
        {"nome": "chrome", "pid": 1234, "pai": "explorer",
         "cpu": pytest.approx(20.0), "alvo": "script-1234.py"},
    ]
    assert leitor.chamadas_maiores == [picos.PROCESSOS_POR_FOTO]


def test_foto_so_por_temperatura(conexao):
    leitor = LeitorProcessosFalso(soma=30.0, maiores=MAIORES)
    montar(conexao, leitor, cpu_uso=40.0, cpu_temp=91.0).uma_amostra()
    fotos = banco.ler_picos(conexao, 0, 2000)
    assert [f["motivo"] for f in fotos] == [picos.MOTIVO_TEMP]
    assert fotos[0]["cpu_temp"] == pytest.approx(91.0)


def test_foto_por_cpu_com_sensores_fora(conexao):
    leitor = LeitorProcessosFalso(soma=80.0, maiores=MAIORES)
    montar(conexao, leitor, cpu_uso=95.0, cpu_temp=None).uma_amostra()
    fotos = banco.ler_picos(conexao, 0, 2000)
    assert [f["motivo"] for f in fotos] == [picos.MOTIVO_CPU]
    assert fotos[0]["cpu_temp"] is None


def test_abaixo_dos_limites_nao_fotografa_nem_le_os_processos(conexao):
    descritos = []

    def descrever(pid):
        descritos.append(pid)
        return (None, None)

    leitor = LeitorProcessosFalso(soma=30.0, maiores=MAIORES)
    coletor = montar(conexao, leitor, cpu_uso=89.9, cpu_temp=89.9,
                     descrever=descrever)
    for _ in range(3):
        coletor.uma_amostra()
    assert banco.ler_picos(conexao, 0, 2000) == []
    # Fora de pico a foto nao pode custar nada.
    assert leitor.chamadas_maiores == []
    assert descritos == []


def test_cadencia_de_uma_foto_a_cada_15_s(conexao):
    # Relogio de 5 s por amostra: t = 0, 5, ..., 30 (sete amostras).
    leitor = LeitorProcessosFalso(soma=80.0, maiores=MAIORES)
    coletor = montar(conexao, leitor, cpu_uso=95.0)
    for _ in range(7):
        coletor.uma_amostra()
    instantes = [f["timestamp"] for f in banco.ler_picos(conexao, 0, 5000)]
    assert instantes == [1000.0, 1015.0, 1030.0]


def test_falha_ao_fotografar_nao_derruba_nada(conexao):
    estado = {"falhar": True}

    def descrever(pid):
        if estado["falhar"]:
            raise RuntimeError("psutil quebrou")
        return ("explorer", None)

    avisos = []
    leitor = LeitorProcessosFalso(soma=80.0, maiores=MAIORES)
    gatilho = picos.GatilhoDePico(intervalo_s=0)
    coletor = montar(conexao, leitor, avisos, cpu_uso=95.0, gatilho=gatilho,
                     descrever=descrever)
    assert coletor.uma_amostra() is True
    assert coletor.uma_amostra() is True
    # A leitura de processos das mesmas amostras esta gravada.
    assert sorted(banco.ler_processos(conexao, 0, 2000)) == [1000.0, 1005.0]
    assert banco.ler_picos(conexao, 0, 2000) == []
    falhas = [a for a in avisos if "pico" in a and "nao consegui" in a]
    assert len(falhas) == 1
    assert "psutil quebrou" in falhas[0]

    estado["falhar"] = False
    assert coletor.uma_amostra() is True
    assert [f["timestamp"] for f in banco.ler_picos(conexao, 0, 2000)] == [1010.0]
    voltas = [a for a in avisos if "pico" in a and "voltei" in a]
    assert len(voltas) == 1


def test_falha_ao_gravar_a_foto_nao_derruba_a_amostra(conexao, monkeypatch):
    # O `try` da foto cobre tambem a gravacao: um banco que recusa a foto
    # nao pode levar junto a amostra de sensores nem a de processos.
    def gravar_pico_quebrado(*_args, **_kwargs):
        raise OSError("disco recusou a foto")

    monkeypatch.setattr(banco, "gravar_pico", gravar_pico_quebrado)
    avisos = []
    leitor = LeitorProcessosFalso(soma=80.0, maiores=MAIORES)
    coletor = montar(conexao, leitor, avisos, cpu_uso=95.0)
    assert coletor.uma_amostra() is True
    assert len(banco.ler_intervalo(conexao, 0, 2000)) == 1
    assert sorted(banco.ler_processos(conexao, 0, 2000)) == [1000.0]
    assert banco.ler_picos(conexao, 0, 2000) == []
    assert len(avisos) == 1
    assert "pico" in avisos[0] and "disco recusou a foto" in avisos[0]


def test_amostra_fora_de_pico_nao_conta_como_volta_da_foto(conexao):
    # Falha numa foto, depois uma amostra FORA de pico: ela nao prova que a
    # foto voltou. O "voltei" so' sai depois de uma foto gravada.
    estado = {"falhar": True}

    def descrever(pid):
        if estado["falhar"]:
            raise RuntimeError("psutil quebrou")
        return ("explorer", None)

    avisos = []
    leitor = LeitorProcessosFalso(soma=80.0, maiores=MAIORES)
    gatilho = picos.GatilhoDePico(intervalo_s=0)
    coletor = montar(conexao, leitor, avisos, cpu_uso=95.0, gatilho=gatilho,
                     descrever=descrever)
    assert coletor.uma_amostra() is True  # pico, foto falha
    coletor._maquina.cpu_uso = 40.0
    estado["falhar"] = False
    assert coletor.uma_amostra() is True  # fora de pico
    assert [a for a in avisos if "voltei" in a] == []
    coletor._maquina.cpu_uso = 95.0
    assert coletor.uma_amostra() is True  # pico, foto gravada
    assert len([a for a in avisos if "voltei" in a]) == 1
    assert [f["timestamp"] for f in banco.ler_picos(conexao, 0, 2000)] == [1010.0]


def test_teto_diario_avisa_uma_vez(conexao):
    avisos = []
    leitor = LeitorProcessosFalso(soma=80.0, maiores=MAIORES)
    gatilho = picos.GatilhoDePico(teto_diario=2, intervalo_s=0)
    coletor = montar(conexao, leitor, avisos, cpu_uso=95.0, gatilho=gatilho)
    for _ in range(6):
        assert coletor.uma_amostra() is True
    assert len(banco.ler_picos(conexao, 0, 5000)) == 2
    assert len([a for a in avisos if "teto" in a]) == 1


def test_teto_rearma_no_dia_seguinte(conexao):
    # Meio-dia local de dois dias seguidos: o teto avisa de novo no dia 2.
    import time
    dia1 = time.mktime((2026, 10, 17, 12, 0, 0, 0, 0, -1))
    dia2 = time.mktime((2026, 10, 18, 12, 0, 0, 0, 0, -1))
    instantes = [dia1, dia1 + 5, dia1 + 10, dia2, dia2 + 5, dia2 + 10]
    avisos = []
    leitor = LeitorProcessosFalso(soma=80.0, maiores=MAIORES)
    gatilho = picos.GatilhoDePico(teto_diario=1, intervalo_s=0)
    coletor = montar(conexao, leitor, avisos, cpu_uso=95.0, gatilho=gatilho,
                     instantes=instantes)
    for _ in range(6):
        coletor.uma_amostra()
    assert len(banco.ler_picos(conexao, 0, dia2 + 100)) == 2
    assert len([a for a in avisos if "teto" in a]) == 2


def test_leitor_sem_maiores_instancias_fotografa_lista_vazia(conexao):
    avisos = []
    leitor = LeitorProcessosFalso(soma=80.0)
    coletor = montar(conexao, leitor, avisos, cpu_uso=95.0)
    assert coletor.uma_amostra() is True
    fotos = banco.ler_picos(conexao, 0, 2000)
    assert len(fotos) == 1
    assert fotos[0]["processos"] == []
    assert not any("pico" in a for a in avisos)


def test_maiores_instancias_none_fotografa_lista_vazia(conexao):
    leitor = LeitorProcessosFalso(soma=None, maiores=None)
    montar(conexao, leitor, cpu_uso=95.0).uma_amostra()
    fotos = banco.ler_picos(conexao, 0, 2000)
    assert len(fotos) == 1
    assert fotos[0]["processos"] == []
    assert fotos[0]["cpu_sem_dono"] is None


def test_padroes_do_coletor(conexao):
    coletor = Coletor(conexao, leitor_maquina=MaquinaFalsa(),
                      leitor_processos=LeitorProcessosFalso())
    assert isinstance(coletor._gatilho_de_pico, picos.GatilhoDePico)
    assert coletor._descrever_processo is picos.descrever_processo
