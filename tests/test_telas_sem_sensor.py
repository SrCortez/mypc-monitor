"""As telas escondem o que o `local.json` diz que a maquina nao tem.

Caso real: mini PC sem placa de video dedicada, com cartoes e linhas de GPU
eternamente em traco."""

import pytest

from mypc_monitor import local
from mypc_monitor.gui.ao_vivo import AbaAoVivo
from mypc_monitor.gui.hardware_aba import AbaHardware
from mypc_monitor.gui.historico import texto_do_ponto
from mypc_monitor.gui.modelo_ao_vivo import ModeloAoVivo
from mypc_monitor.gui.modelo_hardware import CARTOES, ModeloHardware
from mypc_monitor.gui.overlay_janela import JanelaOverlay

MINI = frozenset({
    "gpu_uso", "gpu_temp", "gpu_clock", "gpu_vram_mb", "gpu_vram_total_mb",
    "ventoinha_cpu_rpm", "ventoinha_gpu_rpm",
})


@pytest.fixture(scope="module")
def app():
    from PyQt6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def mini(monkeypatch):
    monkeypatch.setattr(local, "campos_sem_sensor", lambda arquivo=None: MINI)


class _Maquina:
    def ler(self):
        return {"cpu_uso": 10.0, "ram_uso": 40.0}


class _Processos:
    def ler(self, n):
        return {"cpu": [], "memoria": [], "gpu": []}


def _ao_vivo():
    return ModeloAoVivo(ler_sensores=lambda: ({"cpu_temp": 50.0}, None),
                        leitor_maquina=_Maquina(), leitor_processos=_Processos())


def _hardware():
    return ModeloHardware(ler_sensores=lambda: ({}, None), criar_maquina=_Maquina,
                          criar_processos=_Processos)


def test_ao_vivo_sem_cartoes_de_gpu(mini):
    assert [c["chave"] for c in _ao_vivo().cartoes()] == ["cpu", "ram"]


@pytest.mark.parametrize("layout", ["cartoes", "medidores", "graficos"])
def test_aba_ao_vivo_monta_so_o_que_existe(mini, app, tmp_path, layout):
    aba = AbaAoVivo(modelo=_ao_vivo(), caminho_preferencias=tmp_path / "p.json")
    aba.trocar_layout(layout)
    aba.atualizar()
    if layout == "graficos":
        assert set(aba._curvas) == {"cpu", "ram"}
    else:
        assert len(aba._widgets) == 2
    assert aba.texto_aviso() == ""


def test_aba_hardware_sem_ventoinhas(mini, app):
    aba = AbaHardware(modelo=_hardware())
    assert len(aba.textos_cartoes()) == len(CARTOES) - 2


def test_overlay_sem_linha_de_gpu(mini, app, tmp_path):
    janela = JanelaOverlay(caminho_preferencias=tmp_path / "o.json")
    assert set(janela._rotulos) == {"cpu", "cpu_temp", "ram"}


def test_rodape_do_historico_sem_gpu(mini):
    texto = texto_do_ponto(0, {"cpu_uso": 10.0, "cpu_temp": 50.0}, "5s")
    assert "GPU" not in texto and "CPU 10% · 50°C" in texto


def test_maquina_completa_continua_com_tudo(monkeypatch):
    monkeypatch.setattr(local, "campos_sem_sensor", lambda arquivo=None: frozenset())
    assert len(_ao_vivo().cartoes()) == 4
    assert len(_hardware().cartoes()) == len(CARTOES)
    assert "GPU — · —" in texto_do_ponto(0, {}, "5s")
