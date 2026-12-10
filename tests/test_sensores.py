import json
from pathlib import Path

import pytest

from mypc_monitor import sensores

CAPTURA = Path(__file__).parent / "dados" / "lhm-capturado.json"


@pytest.fixture
def arvore_real():
    return json.loads(CAPTURA.read_text(encoding="utf-8"))


CHAVES = {
    "cpu_temp", "cpu_clock", "cpu_watts",
    "gpu_uso", "gpu_temp", "gpu_clock", "gpu_watts", "gpu_vram_mb",
    "gpu_vram_total_mb",
    "ventoinha_cpu_rpm", "ventoinha_gpu_rpm",
}


def no_de_hardware(texto, icone, filhos):
    return {"Text": texto, "ImageURL": f"images_icon/{icone}", "Children": filhos}


def grupo(texto, sensores_do_grupo):
    return {"Text": texto, "Children": sensores_do_grupo}


def sensor(texto, tipo, valor):
    return {"Text": texto, "Type": tipo, "Value": valor, "Children": []}


def test_devolve_sempre_as_dez_chaves(arvore_real):
    assert set(sensores.extrair(arvore_real)) == CHAVES


def test_arvore_vazia_devolve_tudo_none():
    valores = sensores.extrair({"Text": "vazio", "Children": []})
    assert set(valores.values()) == {None}


# --- contra a captura real desta maquina (Ryzen 5 PRO 4650G + RTX 3060 Ti) ---

def test_todos_os_campos_de_cpu_saem_da_captura_real(arvore_real):
    # A versao anterior do parser procurava a palavra "cpu" no caminho e
    # devolvia None nos tres -- num Ryzen o no se chama "AMD Ryzen 5 PRO
    # 4650G with Radeon Graphics" e o sensor, "Core (Tctl/Tdie)".
    valores = sensores.extrair(arvore_real)
    assert 20 < valores["cpu_temp"] < 110
    assert 500 < valores["cpu_clock"] < 7000
    assert 0 < valores["cpu_watts"] < 400


def test_todos_os_campos_de_gpu_saem_da_captura_real(arvore_real):
    valores = sensores.extrair(arvore_real)
    assert 0 <= valores["gpu_uso"] <= 100
    assert 0 < valores["gpu_temp"] < 120
    assert 0 < valores["gpu_clock"] < 6000
    assert 0 < valores["gpu_watts"] < 800


def test_vram_e_a_memoria_da_placa_nao_a_do_direct3d(arvore_real):
    # A arvore real tem "GPU Memory Used" (995 MB), mas tambem "D3D Dedicated
    # Memory Used" e "D3D Shared Memory Used", que TAMBEM contem "used". Pegar
    # o D3D daria um numero plausivel e errado.
    valores = sensores.extrair(arvore_real)
    assert valores["gpu_vram_mb"] == pytest.approx(995.0)


def test_ventoinha_da_cpu_sai_da_captura_real(arvore_real):
    # Vive no no da placa-mae, nao no da CPU.
    assert sensores.extrair(arvore_real)["ventoinha_cpu_rpm"] is not None


def test_extrai_o_total_de_vram_da_captura_real(arvore_real):
    # Sem o total nao da para saber que 957 MB e' pouco ou muito.
    total = sensores.extrair(arvore_real)["gpu_vram_total_mb"]
    assert total > 1000


def test_total_de_vram_nao_pega_a_memoria_do_direct3d():
    arvore = {"Text": "raiz", "Children": [no_de_hardware(
        "GPU", "nvidia.png",
        [grupo("Data", [
            sensor("D3D Dedicated Memory Total", "SmallData", "999,0 MB"),
            sensor("GPU Memory Total", "SmallData", "8192,0 MB"),
        ])],
    )]}
    assert sensores.extrair(arvore)["gpu_vram_total_mb"] == pytest.approx(8192.0)


# --- independencia de fabricante ---

def test_acha_a_cpu_da_intel_com_nome_totalmente_diferente():
    arvore = {"Text": "raiz", "Children": [no_de_hardware(
        "Intel Core i7-13700K", "cpu.png",
        [grupo("Temperatures", [sensor("CPU Package", "Temperature", "48,0 °C")])],
    )]}
    assert sensores.extrair(arvore)["cpu_temp"] == pytest.approx(48.0)


def test_acha_a_gpu_da_amd_pelo_icone():
    arvore = {"Text": "raiz", "Children": [no_de_hardware(
        "AMD Radeon RX 7800 XT", "amd.png",
        [grupo("Load", [sensor("GPU Core", "Load", "73,0 %")])],
    )]}
    assert sensores.extrair(arvore)["gpu_uso"] == pytest.approx(73.0)


def test_nao_confunde_sensor_da_gpu_com_o_da_cpu():
    # Sem separar por no, um "Core" de GPU poderia virar temperatura de CPU.
    arvore = {"Text": "raiz", "Children": [
        no_de_hardware("Alguma CPU", "cpu.png",
                       [grupo("Temperatures", [sensor("Core (Tctl/Tdie)", "Temperature", "61,5 °C")])]),
        no_de_hardware("Alguma GPU", "nvidia.png",
                       [grupo("Temperatures", [sensor("GPU Core", "Temperature", "39,0 °C")])]),
    ]}
    valores = sensores.extrair(arvore)
    assert valores["cpu_temp"] == pytest.approx(61.5)
    assert valores["gpu_temp"] == pytest.approx(39.0)


def test_prefere_a_placa_dedicada_a_integrada():
    # Grafico integrado e placa dedicada podem coexistir, e o icone nao
    # separa os dois (amd.png/intel.png servem para ambos). Pegar a primeira
    # descartaria a dedicada inteira, em silencio.
    integrada = no_de_hardware("AMD Radeon(TM) Graphics", "amd.png", [
        grupo("Load", [sensor("D3D 3D", "Load", "1,0 %")]),
    ])
    dedicada = no_de_hardware("NVIDIA GeForce RTX 3060 Ti", "nvidia.png", [
        grupo("Load", [sensor("GPU Core", "Load", "73,0 %")]),
        grupo("Temperatures", [sensor("GPU Core", "Temperature", "65,0 °C")]),
        grupo("Clocks", [sensor("GPU Core", "Clock", "1900,0 MHz")]),
        grupo("Powers", [sensor("GPU Package", "Power", "180,0 W")]),
    ])
    arvore = {"Text": "raiz", "Children": [integrada, dedicada]}
    valores = sensores.extrair(arvore)
    assert valores["gpu_uso"] == pytest.approx(73.0)
    assert valores["gpu_temp"] == pytest.approx(65.0)


def test_ventoinha_da_cpu_fica_vazia_se_nao_der_para_identificar():
    # Em placas onde o LHM nomeia os fans como "Fan #1"/"Fan #2", chutar o
    # primeiro poderia devolver um fan de gabinete como se fosse o da CPU --
    # numero plausivel e errado. Melhor traco na tela.
    arvore = {"Text": "raiz", "Children": [no_de_hardware(
        "Placa qualquer", "mainboard.png",
        [grupo("Fans", [
            sensor("Fan #1", "Fan", "900 RPM"),
            sensor("Fan #2", "Fan", "1100 RPM"),
        ])],
    )]}
    assert sensores.extrair(arvore)["ventoinha_cpu_rpm"] is None


def test_maquina_sem_placa_de_video_dedicada():
    arvore = {"Text": "raiz", "Children": [no_de_hardware(
        "Alguma CPU", "cpu.png",
        [grupo("Temperatures", [sensor("Core (Tctl/Tdie)", "Temperature", "55,0 °C")])],
    )]}
    valores = sensores.extrair(arvore)
    assert valores["cpu_temp"] == pytest.approx(55.0)
    assert valores["gpu_uso"] is None
    assert valores["gpu_temp"] is None


def test_valor_com_virgula_decimal_e_unidade():
    arvore = {"Text": "raiz", "Children": [no_de_hardware(
        "CPU", "cpu.png",
        [grupo("Temperatures", [sensor("CPU Package", "Temperature", "62,4 °C")])],
    )]}
    assert sensores.extrair(arvore)["cpu_temp"] == pytest.approx(62.4)


def test_sensor_sem_valor_numerico_nao_quebra():
    arvore = {"Text": "raiz", "Children": [no_de_hardware(
        "CPU", "cpu.png",
        [grupo("Temperatures", [sensor("CPU Package", "Temperature", "n/a")])],
    )]}
    assert sensores.extrair(arvore)["cpu_temp"] is None


def test_ler_nao_lanca_com_servidor_fora_do_ar():
    def abrir_quebrado(url, timeout=None):
        raise OSError("conexao recusada")

    valores, motivo = sensores.ler(abrir=abrir_quebrado)
    assert valores is None
    assert "recusada" in motivo


def test_ler_nao_lanca_com_json_malformado():
    class Resposta:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"isto nao e json"

    valores, motivo = sensores.ler(abrir=lambda url, timeout=None: Resposta())
    assert valores is None
    assert motivo


# --- leituras fisicamente impossiveis com a maquina ligada (2-fontes, I1) ---
#
# A captura real, modificada SO no `Value` de um sensor, pelo `SensorId`. No
# banco real: `cpu_temp = 0` em 41 amostras isoladas (78,1 -> 0 -> 77,9 C com
# a CPU a 99%), `cpu_clock = 0` em 26 (24 delas na primeira resposta depois de
# o LHM subir) e `gpu_temp = 0` em 5.

def _com_valor(arvore, sensor_id, valor):
    def anda(no):
        if no.get("SensorId") == sensor_id:
            no["Value"] = valor
            return True
        return any(anda(filho) for filho in no.get("Children") or [])

    assert anda(arvore), f"{sensor_id} nao existe na captura"
    return arvore


@pytest.mark.parametrize("sensor_id, valor, campo", [
    ("/amdcpu/0/temperature/2", "0,0 °C", "cpu_temp"),
    ("/amdcpu/0/temperature/2", "-1,0 °C", "cpu_temp"),
    ("/gpu-nvidia/0/temperature/0", "0,0 °C", "gpu_temp"),
    ("/amdcpu/0/clock/1", "0,0 MHz", "cpu_clock"),
])
def test_leitura_impossivel_vira_ausencia(arvore_real, sensor_id, valor, campo):
    valores = sensores.extrair(_com_valor(arvore_real, sensor_id, valor))
    assert valores[campo] is None
    # So o campo impossivel some: os outros continuam medidos.
    assert valores["cpu_watts"] is not None
    assert valores["gpu_uso"] is not None


def test_zero_legitimo_continua_zero(arvore_real):
    # Regra 1 nos dois sentidos: 0% de GPU e' leitura de verdade.
    arvore = _com_valor(arvore_real, "/gpu-nvidia/0/load/0", "0,0 %")
    assert sensores.extrair(arvore)["gpu_uso"] == 0.0


def test_valor_impossivel_e_a_regra_reaproveitavel():
    assert sensores.valor_impossivel("cpu_temp", 0.0)
    assert sensores.valor_impossivel("gpu_temp", -3.0)
    assert sensores.valor_impossivel("cpu_clock", 0.0)
    assert not sensores.valor_impossivel("cpu_temp", 0.5)
    assert not sensores.valor_impossivel("cpu_clock", 400.0)
    assert not sensores.valor_impossivel("gpu_uso", 0.0)
    assert not sensores.valor_impossivel("gpu_clock", 0.0)
    assert not sensores.valor_impossivel("cpu_temp", None)
