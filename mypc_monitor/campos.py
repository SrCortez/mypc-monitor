"""Campos coletados e conversao entre valor real e inteiro escalado.

O banco guarda INTEGER, nao REAL: o SQLite grava um inteiro pequeno em 1-2
bytes contra 8 fixos de um REAL, o que corta o tamanho da tabela bruta quase
pela metade sem perda de precisao util. `fator` diz por quanto multiplicar
antes de gravar -- 10 preserva uma casa decimal, 1 guarda inteiro.

A ordem de CAMPOS e' a ordem das colunas no banco. Nao reordenar sem migrar.
"""

CAMPOS = (
    ("cpu_uso", 10),
    ("cpu_temp", 10),
    ("cpu_clock", 1),
    ("cpu_watts", 10),
    ("gpu_uso", 10),
    ("gpu_temp", 10),
    ("gpu_clock", 1),
    ("gpu_watts", 10),
    ("gpu_vram_mb", 1),
    ("ram_uso", 10),
    ("ram_mb", 1),
    ("disco_leitura_kbs", 1),
    ("disco_escrita_kbs", 1),
    ("rede_baixada_kbs", 1),
    ("rede_enviada_kbs", 1),
    ("ventoinha_cpu_rpm", 1),
    ("ventoinha_gpu_rpm", 1),
    ("gpu_vram_total_mb", 1),
)

NOMES = tuple(nome for nome, _ in CAMPOS)
FATORES = dict(CAMPOS)


def escalar(valor, fator):
    if valor is None:
        return None
    return round(valor * fator)


def desescalar(inteiro, fator):
    if inteiro is None:
        return None
    return inteiro / fator


def para_linha(amostra):
    """Dict de valores reais -> lista de inteiros na ordem de CAMPOS.

    Campo ausente vira None (coluna vazia), nao zero: "o sensor nao respondeu"
    e "o sensor leu zero" sao coisas diferentes e o grafico precisa distinguir.
    """
    return [escalar(amostra.get(nome), fator) for nome, fator in CAMPOS]


def de_linha(valores):
    return {
        nome: desescalar(valor, fator)
        for (nome, fator), valor in zip(CAMPOS, valores)
    }
