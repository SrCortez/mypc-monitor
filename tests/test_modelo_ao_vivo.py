import pytest

from mypc_monitor.gui.modelo_ao_vivo import JANELA_S, ModeloAoVivo


class MaquinaFalsa:
    def __init__(self):
        self.valores = {"cpu_uso": 40.0, "ram_uso": 50.0, "ram_mb": 8192.0}

    def ler(self):
        return dict(self.valores)


class ProcessosFalsos:
    def ler(self, n=2):
        return {"cpu": [("ffmpeg.exe", 71.0)], "memoria": [], "gpu": []}


def sensores_ok(_url=None):
    return {
        "cpu_temp": 62.0, "cpu_clock": 4100.0,
        "gpu_uso": 88.0, "gpu_temp": 74.0, "gpu_clock": 1900.0,
        "gpu_vram_mb": 4300.0, "gpu_vram_total_mb": 8192.0,
    }, ""


def sensores_fora(_url=None):
    return None, "recusada"


def montar(ler_sensores=sensores_ok, relogio=None):
    return ModeloAoVivo(
        ler_sensores=ler_sensores,
        leitor_maquina=MaquinaFalsa(),
        leitor_processos=ProcessosFalsos(),
        relogio=relogio if relogio is not None else (lambda: 1000.0),
    )


def test_produz_exatamente_quatro_cartoes():
    modelo = montar()
    modelo.atualizar()
    assert [c["chave"] for c in modelo.cartoes()] == ["cpu", "gpu", "ram", "vram"]


def test_cartao_de_cpu_traz_valor_e_detalhe():
    modelo = montar()
    modelo.atualizar()
    cpu = modelo.cartoes()[0]
    assert cpu["valor"] == pytest.approx(40.0)
    assert cpu["unidade"] == "%"
    assert "62" in cpu["detalhe"]
    assert "4,1" in cpu["detalhe"] or "4100" in cpu["detalhe"]


def test_detalhe_omite_o_que_nao_foi_lido():
    modelo = montar(ler_sensores=sensores_fora)
    modelo.atualizar()
    cpu = modelo.cartoes()[0]
    assert cpu["valor"] == pytest.approx(40.0)
    assert "None" not in cpu["detalhe"]
    assert modelo.sensores_disponiveis is False


def test_serie_acumula_a_cada_atualizacao():
    modelo = montar()
    modelo.atualizar()
    modelo.atualizar()
    assert len(modelo.cartoes()[0]["serie"]) == 2


def test_serie_nao_passa_da_janela():
    modelo = montar()
    for _ in range(JANELA_S + 20):
        modelo.atualizar()
    assert len(modelo.cartoes()[0]["serie"]) == JANELA_S


def test_valor_ausente_entra_na_serie_como_none():
    modelo = montar(ler_sensores=sensores_fora)
    modelo.atualizar()
    gpu = modelo.cartoes()[1]
    assert gpu["valor"] is None
    assert gpu["serie"] == [None]


def test_processos_sao_repassados():
    modelo = montar()
    modelo.atualizar()
    assert modelo.processos()["cpu"] == [("ffmpeg.exe", 71.0)]


def test_fracao_de_percentual_e_o_valor_dividido_por_cem():
    modelo = montar()
    modelo.atualizar()
    assert modelo.cartoes()[0]["fracao"] == pytest.approx(0.40)


def test_fracao_de_vram_usa_o_total_da_placa():
    # 4300 de 8192 MB e' pouco mais da metade -- nao "cheio".
    modelo = montar()
    modelo.atualizar()
    vram = modelo.cartoes()[3]
    assert vram["fracao"] == pytest.approx(4300.0 / 8192.0, abs=0.01)


def test_fracao_e_ausente_quando_nao_da_para_calcular():
    modelo = montar(ler_sensores=sensores_fora)
    modelo.atualizar()
    assert modelo.cartoes()[3]["fracao"] is None


def test_detalhe_da_vram_mostra_o_total():
    modelo = montar()
    modelo.atualizar()
    assert "8,0 GB" in modelo.cartoes()[3]["detalhe"]


def test_serie_fracao_da_vram_divide_cada_amostra_pelo_total():
    # Auditoria 3-gui I2: o layout "Graficos grandes" desenha 0-100 e a
    # serie da VRAM vem em MB (1086 MB ficava fora da area). A serie em
    # fracao e' o que a tela plota, amostra por amostra.
    leituras = iter([
        ({"gpu_vram_mb": 1024.0, "gpu_vram_total_mb": 8192.0}, ""),
        ({"gpu_vram_mb": 4096.0, "gpu_vram_total_mb": 8192.0}, ""),
        (None, "recusada"),
    ])
    modelo = montar(ler_sensores=lambda _url=None: next(leituras))
    for _ in range(3):
        modelo.atualizar()
    vram = modelo.cartoes()[3]
    assert vram["serie"] == [1024.0, 4096.0, None]
    assert vram["serie_fracao"] == [pytest.approx(0.125), pytest.approx(0.5), None]


def test_serie_fracao_de_percentual_e_o_valor_dividido_por_cem():
    modelo = montar()
    modelo.atualizar()
    modelo.atualizar()
    assert modelo.cartoes()[0]["serie_fracao"] == [pytest.approx(0.40)] * 2


def test_serie_fracao_nao_passa_da_janela():
    modelo = montar()
    for _ in range(JANELA_S + 5):
        modelo.atualizar()
    assert len(modelo.cartoes()[3]["serie_fracao"]) == JANELA_S
