import pytest

from mypc_monitor import campos


def test_escalar_arredonda_para_inteiro():
    assert campos.escalar(62.44, 10) == 624
    assert campos.escalar(62.46, 10) == 625


def test_escalar_preserva_zero():
    # Nao usar `if not valor`: zero e leitura legitima e sumiria como ausente.
    assert campos.escalar(0.0, 10) == 0


def test_escalar_e_desescalar_aceitam_ausencia():
    assert campos.escalar(None, 10) is None
    assert campos.desescalar(None, 10) is None


def test_ida_e_volta_preserva_uma_casa():
    assert campos.desescalar(campos.escalar(74.3, 10), 10) == pytest.approx(74.3)


def test_para_linha_respeita_a_ordem_de_campos():
    # Ordem canonica esperada, escrita aqui de propósito -- nao deriva de
    # campos.NOMES/campos.CAMPOS em tempo de execucao. Se alguem trocar a
    # posicao de dois campos em CAMPOS (ex.: gpu_clock <-> gpu_watts), o
    # valor de cada campo continua indo pro nome certo (para_linha busca por
    # nome), mas sai na POSICAO errada da lista -- e e' isso que este teste
    # precisa pegar. Por isso cada campo recebe um valor real distinto (seu
    # indice + 1): dois campos trocados de lugar produzem valores escalados
    # diferentes nas posicoes trocadas, e a comparacao de lista inteira falha.
    ordem_esperada = (
        "cpu_uso", "cpu_temp", "cpu_clock", "cpu_watts",
        "gpu_uso", "gpu_temp", "gpu_clock", "gpu_watts", "gpu_vram_mb",
        "ram_uso", "ram_mb",
        "disco_leitura_kbs", "disco_escrita_kbs",
        "rede_baixada_kbs", "rede_enviada_kbs",
        "ventoinha_cpu_rpm", "ventoinha_gpu_rpm",
        "gpu_vram_total_mb",
    )
    assert ordem_esperada == campos.NOMES  # captura campo faltando/adicionado

    amostra = {nome: indice + 1 for indice, nome in enumerate(ordem_esperada)}
    esperado = [
        campos.escalar(indice + 1, campos.FATORES[nome])
        for indice, nome in enumerate(ordem_esperada)
    ]

    assert campos.para_linha(amostra) == esperado


def test_para_linha_aceita_amostra_incompleta():
    linha = campos.para_linha({"cpu_temp": 62.0})
    assert linha[campos.NOMES.index("cpu_temp")] == 620
    assert linha[campos.NOMES.index("gpu_temp")] is None


def test_de_linha_inverte_para_linha():
    amostra = {"cpu_temp": 62.0, "gpu_uso": 88.5}
    volta = campos.de_linha(campos.para_linha(amostra))
    assert volta["cpu_temp"] == pytest.approx(62.0)
    assert volta["gpu_uso"] == pytest.approx(88.5)
    assert volta["cpu_watts"] is None
