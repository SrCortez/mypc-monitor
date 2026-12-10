from mypc_monitor.gui import estilo
import pytest

from mypc_monitor.gui.modelo_hardware import (
    AVISO_SENSORES, CARTOES, JANELA_S, TOP_PROCESSOS, ModeloHardware,
)


class MaquinaFalsa:
    def __init__(self):
        self.valores = {
            "disco_leitura_kbs": 100.0, "disco_escrita_kbs": 50.0,
            "rede_baixada_kbs": 2048.0, "rede_enviada_kbs": 10.0,
        }
        self.explodir = None

    def ler(self):
        if self.explodir is not None:
            raise self.explodir
        return dict(self.valores)


class ProcessosFalsos:
    def __init__(self):
        self.pedidos = []
        self.fechado = 0
        self.explodir = None

    def ler(self, n=2):
        self.pedidos.append(n)
        if self.explodir is not None:
            raise self.explodir
        return {"cpu": [("ffmpeg.exe", 71.0)], "memoria": [], "gpu": []}

    def fechar(self):
        self.fechado += 1


def sensores_ok():
    return {
        "cpu_watts": 45.0, "gpu_watts": 120.0,
        "ventoinha_cpu_rpm": 900.0, "ventoinha_gpu_rpm": 0.0,
        "cpu_temp": 60.0,
    }, ""


def sensores_fora():
    return None, "recusada"


def montar(ler_sensores=sensores_ok):
    maquina = MaquinaFalsa()
    processos = ProcessosFalsos()
    modelo = ModeloHardware(
        ler_sensores=ler_sensores,
        criar_maquina=lambda: maquina,
        criar_processos=lambda: processos,
    )
    return modelo, maquina, processos


def por_chave(modelo):
    return {c["chave"]: c for c in modelo.cartoes()}


def test_produz_os_oito_cartoes_na_ordem_do_spec():
    modelo, _, _ = montar()
    modelo.atualizar()
    assert [c["chave"] for c in modelo.cartoes()] == [
        "consumo_cpu", "consumo_gpu", "ventoinha_cpu", "ventoinha_gpu",
        "disco_leitura", "disco_escrita", "rede_baixada", "rede_enviada",
    ]
    assert len(CARTOES) == 8


def test_watts_e_rpm_chegam_aos_cartoes_certos():
    modelo, _, _ = montar()
    modelo.atualizar()
    cartoes = por_chave(modelo)
    assert cartoes["consumo_cpu"]["valor"] == pytest.approx(45.0)
    assert cartoes["consumo_cpu"]["unidade"] == "W"
    assert cartoes["consumo_cpu"]["cor"] == estilo.SERIES["cpu"]
    assert cartoes["consumo_gpu"]["valor"] == pytest.approx(120.0)
    assert cartoes["consumo_gpu"]["cor"] == estilo.SERIES["gpu"]
    assert cartoes["ventoinha_cpu"]["valor"] == pytest.approx(900.0)
    assert cartoes["ventoinha_cpu"]["unidade"] == "RPM"


def test_disco_e_rede_chegam_aos_cartoes_certos():
    modelo, _, _ = montar()
    modelo.atualizar()
    cartoes = por_chave(modelo)
    assert cartoes["disco_leitura"]["valor"] == pytest.approx(100.0)
    assert cartoes["disco_escrita"]["valor"] == pytest.approx(50.0)
    assert cartoes["rede_baixada"]["valor"] == pytest.approx(2048.0)
    assert cartoes["rede_enviada"]["valor"] == pytest.approx(10.0)
    assert cartoes["rede_baixada"]["unidade"] == "KB/s"


def test_zero_e_zero_e_ausente_e_none():
    modelo, maquina, _ = montar()
    maquina.valores["disco_leitura_kbs"] = 0.0
    del maquina.valores["rede_enviada_kbs"]
    modelo.atualizar()
    cartoes = por_chave(modelo)
    # Ventoinha da GPU parada (0 RPM) e disco sem leitura sao FATOS medidos.
    assert cartoes["ventoinha_gpu"]["valor"] == 0.0
    assert cartoes["ventoinha_gpu"]["valor"] is not None
    assert cartoes["disco_leitura"]["valor"] == 0.0
    assert cartoes["disco_leitura"]["valor"] is not None
    # Campo que a fonte nao trouxe e' ausencia.
    assert cartoes["rede_enviada"]["valor"] is None


def test_primeira_leitura_sem_taxa_passa_como_none_nao_como_zero():
    modelo, maquina, _ = montar()
    for nome in list(maquina.valores):
        maquina.valores[nome] = None
    modelo.atualizar()
    assert por_chave(modelo)["disco_leitura"]["valor"] is None
    assert por_chave(modelo)["disco_leitura"]["serie"] == [None]


def test_nenhum_cartao_tem_fracao():
    modelo, _, _ = montar()
    modelo.atualizar()
    cartoes = modelo.cartoes()
    assert len(cartoes) > 0  # all() sobre lista vazia e' verdade vacua
    assert all(c["fracao"] is None for c in cartoes)


def test_sensores_fora_deixa_watts_e_rpm_ausentes_e_disco_e_rede_vivos():
    modelo, _, _ = montar(ler_sensores=sensores_fora)
    modelo.atualizar()
    cartoes = por_chave(modelo)
    for chave in ("consumo_cpu", "consumo_gpu", "ventoinha_cpu", "ventoinha_gpu"):
        assert cartoes[chave]["valor"] is None
    assert cartoes["disco_leitura"]["valor"] == pytest.approx(100.0)
    assert cartoes["rede_baixada"]["valor"] == pytest.approx(2048.0)
    assert modelo.sensores_disponiveis is False
    assert AVISO_SENSORES in modelo.aviso()
    assert "LibreHardwareMonitor" in modelo.aviso()


def test_sensores_no_ar_nao_geram_aviso():
    modelo, _, _ = montar()
    modelo.atualizar()
    assert modelo.sensores_disponiveis is True
    assert modelo.aviso() == ""


def test_sensor_que_volta_deixa_buraco_na_serie_e_limpa_o_aviso():
    estados = [sensores_fora, sensores_ok]
    modelo, _, _ = montar(ler_sensores=lambda: estados.pop(0)())
    modelo.atualizar()
    modelo.atualizar()
    assert por_chave(modelo)["consumo_cpu"]["serie"] == [None, 45.0]
    assert modelo.aviso() == ""


def test_sensores_que_levantam_excecao_nao_derrubam_o_modelo():
    def explode():
        raise RuntimeError("boom")

    modelo, _, _ = montar(ler_sensores=explode)
    modelo.atualizar()
    assert por_chave(modelo)["disco_leitura"]["valor"] == pytest.approx(100.0)
    assert modelo.sensores_disponiveis is False


def test_maquina_que_falha_nao_apaga_sensores_nem_processos():
    modelo, maquina, _ = montar()
    maquina.explodir = OSError("contador sumiu")
    modelo.atualizar()
    cartoes = por_chave(modelo)
    assert cartoes["disco_leitura"]["valor"] is None
    assert cartoes["rede_baixada"]["valor"] is None
    assert cartoes["consumo_cpu"]["valor"] == pytest.approx(45.0)
    assert modelo.processos()["cpu"] == [("ffmpeg.exe", 71.0)]
    assert "disco e rede" in modelo.aviso()
    assert "contador sumiu" in modelo.aviso()


def test_aviso_de_maquina_some_quando_a_leitura_volta():
    modelo, maquina, _ = montar()
    maquina.explodir = OSError("contador sumiu")
    modelo.atualizar()
    maquina.explodir = None
    modelo.atualizar()
    assert modelo.aviso() == ""


def test_processos_que_falham_nao_apagam_o_resto_e_avisam_com_a_causa():
    modelo, _, processos = montar()
    processos.explodir = OSError("pdh fora")
    modelo.atualizar()
    assert por_chave(modelo)["consumo_cpu"]["valor"] == pytest.approx(45.0)
    assert modelo.processos() == {"cpu": [], "memoria": [], "gpu": []}
    assert "processos" in modelo.aviso()
    assert "pdh fora" in modelo.aviso()


def test_pede_o_top_15_ao_leitor_de_processos():
    modelo, _, processos = montar()
    modelo.atualizar()
    assert TOP_PROCESSOS == 15
    assert processos.pedidos == [15]
    assert modelo.processos()["cpu"] == [("ffmpeg.exe", 71.0)]


def test_serie_guarda_so_os_ultimos_60():
    modelo, _, _ = montar()
    for _ in range(JANELA_S + 5):
        modelo.atualizar()
    assert JANELA_S == 60
    assert len(por_chave(modelo)["consumo_cpu"]["serie"]) == JANELA_S


def test_atualizar_sem_iniciar_inicia_sozinho():
    modelo, _, processos = montar()
    modelo.atualizar()
    assert processos.pedidos == [15]


def test_parar_descarta_o_estado_e_fecha_o_leitor_de_processos():
    # FALSIFICAR: tirar `self._zerar()` de `parar` deve deixar este vermelho.
    modelo, _, processos = montar()
    for _ in range(3):
        modelo.atualizar()
    assert len(por_chave(modelo)["consumo_cpu"]["serie"]) == 3
    modelo.parar()
    assert processos.fechado == 1
    assert por_chave(modelo)["consumo_cpu"]["serie"] == []
    assert por_chave(modelo)["consumo_cpu"]["valor"] is None
    assert modelo.processos() == {"cpu": [], "memoria": [], "gpu": []}


def test_iniciar_de_novo_recria_os_leitores():
    criados = []

    def criar_maquina():
        criados.append("maquina")
        return MaquinaFalsa()

    def criar_processos():
        criados.append("processos")
        return ProcessosFalsos()

    modelo = ModeloHardware(
        ler_sensores=sensores_ok,
        criar_maquina=criar_maquina,
        criar_processos=criar_processos,
    )
    modelo.iniciar()
    modelo.parar()
    modelo.iniciar()
    assert criados == ["maquina", "processos", "maquina", "processos"]


def test_falha_ao_criar_um_leitor_nao_impede_o_outro():
    def criar_maquina():
        raise OSError("sem psutil")

    processos = ProcessosFalsos()
    modelo = ModeloHardware(
        ler_sensores=sensores_ok,
        criar_maquina=criar_maquina,
        criar_processos=lambda: processos,
    )
    modelo.atualizar()
    cartoes = por_chave(modelo)
    assert cartoes["disco_leitura"]["valor"] is None
    assert cartoes["consumo_cpu"]["valor"] == pytest.approx(45.0)
    assert modelo.processos()["cpu"] == [("ffmpeg.exe", 71.0)]
    assert "sem psutil" in modelo.aviso()


def test_excecao_do_fechar_do_leitor_nao_sobe():
    class ProcessosFalsos_FecharFalha:
        def ler(self, n=None):
            return {"cpu": [("test.exe", 10.0)], "memoria": [], "gpu": []}

        def fechar(self):
            raise OSError("PDH query closed")

    modelo = ModeloHardware(
        ler_sensores=sensores_ok,
        criar_processos=ProcessosFalsos_FecharFalha,
    )
    modelo.atualizar()
    assert len(por_chave(modelo)["consumo_cpu"]["serie"]) == 1
    modelo.parar()
    assert por_chave(modelo)["consumo_cpu"]["serie"] == []


def test_iniciar_apos_parar_com_excecao_nao_sobe():
    class ProcessosFalsos_FecharFalha:
        def ler(self, n=None):
            return {"cpu": [], "memoria": [], "gpu": []}

        def fechar(self):
            raise OSError("PDH query closed")

    modelo = ModeloHardware(
        ler_sensores=sensores_ok,
        criar_processos=ProcessosFalsos_FecharFalha,
    )
    modelo.iniciar()
    modelo.parar()
    modelo.iniciar()
    assert modelo.processos() == {"cpu": [], "memoria": [], "gpu": []}


def test_parar_duas_vezes_nao_sobe():
    modelo = ModeloHardware(ler_sensores=sensores_ok)
    modelo.iniciar()
    modelo.parar()
    modelo.parar()
    assert por_chave(modelo)["consumo_cpu"]["serie"] == []


def test_parar_antes_de_iniciar_nao_sobe():
    modelo = ModeloHardware(ler_sensores=sensores_ok)
    modelo.parar()
    assert por_chave(modelo)["consumo_cpu"]["serie"] == []


def test_maquina_padrao_do_hardware_nao_le_cpu(monkeypatch):
    # Dois LeitorMaquina no mesmo thread zeram o baseline de cpu_percent um
    # do outro; o do Hardware nao usa cpu_uso, entao nao pode le-lo.
    criados = []

    class MaquinaGravada:
        def __init__(self, **kwargs):
            criados.append(kwargs)

    monkeypatch.setattr(
        "mypc_monitor.gui.modelo_hardware.LeitorMaquina", MaquinaGravada
    )
    modelo = ModeloHardware(
        ler_sensores=sensores_ok, criar_processos=ProcessosFalsos
    )
    modelo.iniciar()
    assert criados == [{"ler_cpu": False}]
