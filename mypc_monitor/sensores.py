"""Leitura e parsing da arvore de sensores do LibreHardwareMonitor.

O LHM expoe uma arvore JSON (Text/Children/Value/Type) sem indice fixo -- o
formato muda conforme o hardware instalado. `extrair` primeiro localiza o NO
de cada hardware pelo campo `ImageURL` (cpu.png, nvidia.png, mainboard.png) e
so entao procura o sensor dentro daquele no.

Identificar por icone, e nao por palavra no nome, porque o nome e' do modelo:
num Ryzen o no se chama "AMD Ryzen 5 PRO 4650G with Radeon Graphics" e o
sensor de temperatura, "Core (Tctl/Tdie)" -- procurar "cpu" ali devolveria
None em silencio. Confirmado na captura real desta maquina (Tarefa 2).

A chave do tipo de sensor e' `Type`, NAO `SensorType`. Ver Tarefa 2 do plano
para o defeito de 25/08/2026 que esse detalhe causou.

Daqui saem apenas os valores que so o LHM tem. Uso de CPU, memoria, disco e
rede vem do psutil (mypc_monitor/maquina.py), que responde mesmo com o LHM
desligado.
"""

import json
import re
import urllib.request

URL_PADRAO = "http://localhost:8085/data.json"

_NUMERO = re.compile(r"[-+]?\d+(?:[.,]\d+)?")


def _valor_numerico(texto):
    """'62,4 °C' -> 62.4. `Value` sempre traz numero e unidade juntos."""
    if texto is None:
        return None
    achado = _NUMERO.search(str(texto).replace(",", "."))
    return float(achado.group()) if achado else None


ICONES_CPU = ("cpu.png",)
ICONES_GPU = ("nvidia.png", "amd.png", "ati.png", "intel.png")
ICONES_PLACA = ("mainboard.png",)


def _hardwares(no, icones):
    """TODOS os nos de hardware cujo ImageURL bata com um dos icones.

    Busca em profundidade porque o nivel varia (raiz > computador > hardware).
    """
    icone = (no.get("ImageURL") or "").lower()
    if any(icone.endswith(alvo) for alvo in icones):
        return [no]
    achados = []
    for filho in no.get("Children") or []:
        achados.extend(_hardwares(filho, icones))
    return achados


def _hardware(no, icones):
    achados = _hardwares(no, icones)
    return achados[0] if achados else None


def _gpu_principal(dados_json):
    """A placa de video que interessa, quando ha mais de uma.

    Maquinas com grafico integrado (o Ryzen 4650G desta casa tem Radeon
    embutido) podem expor DOIS nos de GPU, e `intel.png`/`amd.png` servem
    tanto para integrada quanto para dedicada -- nao da para separar pelo
    icone. Pegar a primeira que aparecer poderia descartar a placa dedicada
    inteira e reportar so a integrada, em silencio.

    Criterio: a placa com MAIS sensores. Uma dedicada expoe dezenas (clocks,
    temperaturas, potencias, D3D); uma integrada, poucos. E' heuristica, mas
    erra para o lado seguro e nao depende de nome de modelo.
    """
    nos = _hardwares(dados_json, ICONES_GPU)
    if not nos:
        return None
    # `max` devolve o primeiro em caso de empate.
    return max(nos, key=lambda no: len(_sensores(no)))


def _sensores(no):
    """(nome_minusculo, tipo, valor) de cada folha com `Type` DENTRO do no."""
    if no is None:
        return []
    achados = []

    def anda(atual):
        filhos = atual.get("Children") or []
        if not filhos and "Type" in atual:
            achados.append((
                (atual.get("Text") or "").strip().lower(),
                atual.get("Type"),
                _valor_numerico(atual.get("Value")),
            ))
        for filho in filhos:
            anda(filho)

    anda(no)
    return achados


def _achar(sensores_do_no, tipo, preferidas=(), proibidas=(), exigir=False):
    """Sensor do tipo pedido, dentro de um no de hardware ja escolhido.

    `preferidas` e' ordem de preferencia: nomes variam entre fabricantes, e
    dentro do no certo uma temperatura de CPU qualquer e' melhor que nenhuma.
    `proibidas` e' exigencia -- descarta sensores do tipo certo que medem
    outra coisa (o "hot spot" da GPU, a memoria do Direct3D).

    `exigir=True` desliga o fallback: sem nenhuma preferida batendo, devolve
    None em vez de chutar o primeiro. Use quando um palpite errado seria
    INDISTINGUIVEL de um dado certo. O caso concreto e' a ventoinha da CPU:
    em placas onde o LHM nomeia os fans como "Fan #1", "Fan #2", o primeiro da
    lista pode ser um fan de gabinete, e reportar isso como rotacao da CPU
    seria um numero plausivel e errado -- a mesma classe de defeito que a
    captura real (Tarefa 2) existe para impedir. Melhor um traco na tela.
    """
    candidatos = [
        (nome, valor)
        for nome, tipo_sensor, valor in sensores_do_no
        if tipo_sensor == tipo
        and valor is not None
        and not any(p in nome for p in proibidas)
    ]
    for preferida in preferidas:
        for nome, valor in candidatos:
            if preferida in nome:
                return valor
    if exigir:
        return None
    return candidatos[0][1] if candidatos else None


# Regra 1 ao contrario: "zero e' zero, nunca ausencia" -- MAS so quando o zero
# pode ter sido medido. Uma temperatura de CPU ou GPU <= 0 C e um clock de CPU
# de 0 MHz sao fisicamente impossiveis com a maquina ligada (e o coletor so
# le com ela ligada): sao falha do sensor, e gravar como zero inventaria um
# dado que ninguem mediu. Medido no banco real em 22/10/2026 (auditoria
# 2-fontes, I1): `cpu_temp = 0` em 41 amostras isoladas (78,1 -> 0 -> 77,9 C
# com a CPU a 99%), `cpu_clock = 0` em 26 (24 delas na PRIMEIRA resposta do
# LHM depois de subir; o proprio LHM mostra Min = 0,0 MHz) e `gpu_temp = 0`
# em 5. A media do minuto incluia o zero (78 -> ~71,5 C) e `amostras_1min` e'
# permanente.
#
# Fora daqui o zero continua legitimo: 0% de GPU, 0 RPM de uma ventoinha
# parada (as `System Fan` desta placa leem 0 de verdade), 0 W. O clock da
# GPU fica de fora de proposito: nada no banco mostrou um 0 falso nele, e uma
# regra sem medida seria palpite.
TEMPERATURAS_SEM_ZERO = ("cpu_temp", "gpu_temp")
CLOCKS_SEM_ZERO = ("cpu_clock",)


def valor_impossivel(campo, valor):
    """True se `valor` e' uma leitura fisicamente impossivel de `campo` com a
    maquina ligada -- falha do sensor, que deve virar `None` (regra 1).
    Funcao pura: `extrair` a aplica na leitura, e um reparo do historico pode
    aplica-la nas linhas ja gravadas. `None` nunca e' impossivel: ja e'
    ausencia."""
    if valor is None:
        return False
    if campo in TEMPERATURAS_SEM_ZERO:
        return valor <= 0
    if campo in CLOCKS_SEM_ZERO:
        return valor == 0
    return False


def extrair(dados_json):
    valores = _extrair_bruto(dados_json)
    return {
        campo: None if valor_impossivel(campo, valor) else valor
        for campo, valor in valores.items()
    }


def _extrair_bruto(dados_json):
    cpu = _sensores(_hardware(dados_json, ICONES_CPU))
    gpu = _sensores(_gpu_principal(dados_json))
    placa = _sensores(_hardware(dados_json, ICONES_PLACA))

    return {
        # "tctl" e' o nome na AMD, "package" na Intel.
        "cpu_temp": _achar(cpu, "Temperature", ("tctl", "package", "core")),
        "cpu_clock": _achar(
            cpu, "Clock", ("average", "core"), ("bus", "effective")
        ),
        "cpu_watts": _achar(cpu, "Power", ("package", "core")),
        "gpu_uso": _achar(
            gpu, "Load", ("core",),
            ("memory", "d3d", "bus", "power", "video"),
        ),
        "gpu_temp": _achar(gpu, "Temperature", ("core",), ("hot spot",)),
        "gpu_clock": _achar(gpu, "Clock", ("core",), ("memory",)),
        "gpu_watts": _achar(gpu, "Power", ("package",)),
        # "d3d dedicated memory used" e "d3d shared memory used" tambem contem
        # "used" e dariam um numero plausivel e errado.
        "gpu_vram_mb": _achar(
            gpu, "SmallData", ("memory used",),
            ("d3d", "free", "total", "shared"),
        ),
        "gpu_vram_total_mb": _achar(
            gpu, "SmallData", ("memory total",), ("d3d", "free", "shared")
        ),
        # A ventoinha da CPU vive no no da PLACA-MAE, nao no da CPU. `exigir`
        # porque um fan de gabinete reportado como fan da CPU seria
        # indistinguivel do dado certo.
        "ventoinha_cpu_rpm": _achar(
            placa, "Fan", ("cpu",), ("gpu",), exigir=True
        ),
        "ventoinha_gpu_rpm": _achar(gpu, "Fan"),
    }


def ler(url=None, abrir=None, timeout_s=5):
    """Nunca lanca: LHM desligado, rede fora ou JSON malformado sao esperados."""
    abrir = urllib.request.urlopen if abrir is None else abrir
    url = url or URL_PADRAO
    try:
        with abrir(url, timeout=timeout_s) as resposta:
            dados = json.loads(resposta.read().decode("utf-8"))
        return extrair(dados), ""
    except Exception as erro:
        return None, str(erro)
