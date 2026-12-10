"""Modelo da aba Programas (spec 2026-09-18, secao 6). Sem Qt.

Uso = amostras de `foco_5s` dentro de intervalos `em_uso` de `sessoes`, vezes
o passo de 5 s. Nas horas do SRUM em que o coletor nao tem NENHUMA amostra, o
`entrada_s` do SRUM preenche. As duas fontes nunca se somam na mesma hora.
"""

import bisect
from collections import Counter

from mypc_monitor import banco
from mypc_monitor.coletor import INTERVALO_PADRAO_S
from mypc_monitor.gui.modelo_sessoes import SEGUNDOS_POR_DIA, dia_de, meia_noite

# Clock base do Ryzen 5 PRO 4650G. O clock real varia; a sondagem ficou a
# 10-30% do coletor. A tela rotula a CPU como ESTIMATIVA.
CLOCK_NOMINAL_HZ = 3.7e9
SEGUNDOS_POR_HORA = 3600.0


def _somar(atual, valor):
    if valor is None:
        return atual
    if atual is None:
        return valor
    return atual + valor


def _trechos_em_uso(intervalos):
    """Os `em_uso`, ordenados e unidos, como `(inicios, fins)` para bisect."""
    trechos = sorted(
        (intervalo["inicio"], intervalo["fim"])
        for intervalo in intervalos if intervalo["estado"] == "em_uso"
    )
    unidos = []
    for inicio, fim in trechos:
        if unidos and inicio <= unidos[-1][1]:
            unidos[-1] = (unidos[-1][0], max(unidos[-1][1], fim))
        else:
            unidos.append((inicio, fim))
    return [inicio for inicio, _ in unidos], [fim for _, fim in unidos]


def _coletor_cobre(instantes, hora_fim):
    posicao = bisect.bisect_left(instantes, hora_fim - SEGUNDOS_POR_HORA)
    return posicao < len(instantes) and instantes[posicao] < hora_fim


def somar_programas(focos, intervalos, linhas_srum, desde):
    """`focos` pode trazer amostras de ATE 1 h antes de `desde`: elas servem
    so' para saber se o coletor cobriu a primeira hora do SRUM, e nao contam
    uso. `uso_s` e' `None` so' quando o periodo nao teve medicao de uso
    nenhuma; um programa sem uso num periodo medido tem `0.0`.

    Os dois caches (`por_nome`, `cobre_hora`) sao so' velocidade -- Task 8
    das correcoes da auditoria, 3-gui I3: o `setdefault` montava um dict novo
    a cada uma das 390 mil amostras de 30 dias, e o SRUM repete a mesma
    `hora_fim` para cada programa. O resultado e' o MESMO
    (`tests/test_modelo_programas_rapido.py` compara com a versao antiga)."""
    inicios, fins = _trechos_em_uso(intervalos)
    instantes = [instante for instante, _nome in focos]
    programas = {}
    por_nome = {}
    uso_medido = False

    def programa(nome):
        linha = por_nome.get(nome)
        if linha is None:
            chave = nome.casefold()
            linha = programas.get(chave)
            if linha is None:
                linha = programas[chave] = {
                    "nome": nome, "uso_s": None, "origens": set(),
                    "cpu_ciclos": None, "rede_bytes": None,
                }
            por_nome[nome] = linha
        return linha

    # `focos` vem ORDENADO por instante (`banco.ler_foco` tem `ORDER BY`; o
    # `_coletor_cobre` ja' dependia disso). Em vez de um bisect por amostra,
    # cada trecho `em_uso` conta as amostras que caem nele de uma vez: os
    # trechos sao disjuntos e semiabertos (`_trechos_em_uso` os une), entao
    # e' a mesma regra do bisect por amostra que havia aqui. O programa
    # nasce na PRIMEIRA grafia vista no periodo, como antes --
    # `dict.fromkeys` guarda a ordem. Somar `5.0 * n` de uma vez da' o mesmo
    # float que somar `5.0` n vezes: sao inteiros, exatos em ponto flutuante.
    nomes = [nome for _instante, nome in focos]
    inicio_periodo = bisect.bisect_left(instantes, desde)
    if inicio_periodo < len(focos):
        uso_medido = True
    for nome in dict.fromkeys(nomes[inicio_periodo:]):
        if nome is not None:
            programa(nome)
    contagem = Counter()
    for inicio, fim in zip(inicios, fins):
        de = max(bisect.bisect_left(instantes, inicio), inicio_periodo)
        ate = bisect.bisect_left(instantes, fim)
        if de < ate:
            contagem.update(nomes[de:ate])
    for nome, amostras in contagem.items():
        if nome is None:
            continue
        linha = programa(nome)
        linha["uso_s"] = _somar(linha["uso_s"], INTERVALO_PADRAO_S * amostras)
        linha["origens"].add("coletor")

    # 109 mil linhas em 30 dias: `_somar` escrito por extenso (mesma regra --
    # `None` nao soma, nao zera) e o programa achado direto no cache.
    cobre_hora = {}
    for registro in linhas_srum:
        nome = registro["nome"]
        linha = por_nome.get(nome) or programa(nome)
        ciclos = registro["cpu_ciclos"]
        if ciclos is not None:
            atual = linha["cpu_ciclos"]
            linha["cpu_ciclos"] = ciclos if atual is None else atual + ciclos
        enviados, recebidos = registro["bytes_enviados"], registro["bytes_recebidos"]
        if enviados is not None:
            atual = linha["rede_bytes"]
            linha["rede_bytes"] = enviados if atual is None else atual + enviados
        if recebidos is not None:
            atual = linha["rede_bytes"]
            linha["rede_bytes"] = recebidos if atual is None else atual + recebidos
        if registro["entrada_s"] is not None:
            hora_fim = registro["hora_fim"]
            cobre = cobre_hora.get(hora_fim)
            if cobre is None:
                cobre = cobre_hora[hora_fim] = _coletor_cobre(instantes, hora_fim)
            if not cobre:
                uso_medido = True
                linha["uso_s"] = _somar(linha["uso_s"], registro["entrada_s"])
                linha["origens"].add("srum")

    saida = []
    for linha in programas.values():
        uso = linha["uso_s"]
        if uso is None and uso_medido:
            uso = 0.0
        ciclos = linha["cpu_ciclos"]
        saida.append({
            "nome": linha["nome"], "uso_s": uso, "origens": linha["origens"],
            "cpu_nucleo_h": None if ciclos is None else ciclos / CLOCK_NOMINAL_HZ / SEGUNDOS_POR_HORA,
            "rede_bytes": linha["rede_bytes"],
        })
    saida.sort(key=lambda l: (
        l["uso_s"] is None, -(l["uso_s"] if l["uso_s"] is not None else 0.0),
        -(l["cpu_nucleo_h"] if l["cpu_nucleo_h"] is not None else 0.0),
        l["nome"].casefold(),
    ))
    return saida


def _dias_medidos(focos, linhas_srum, desde, dia=dia_de):
    """Dias LOCAIS distintos com alguma medicao de uso dentro do periodo:
    uma amostra de foco com `timestamp >= desde`, ou uma hora do SRUM com
    `entrada_s` != None.

    `focos` vem ORDENADO por instante (`banco.ler_foco` tem `ORDER BY`). Em
    vez de um `dia(instante)` por amostra -- 390 mil `strftime` e ~1 s em 30
    dias, auditoria 3-gui I3 -- cada dia acha a sua fronteira por bisect,
    com o proprio `dia` como chave: a data local nunca anda para tras ao
    longo do tempo (nem com horario de verao, cuja troca e' na meia-noite e
    so' pula ou repete a ultima hora do dia anterior), entao a lista de dias
    e' ordenada e o bisect vale. O resultado e' o MESMO da versao por
    amostra (`tests/test_modelo_programas_rapido.py`, inclusive com um
    relogio falso de horario de verao injetado em `dia`). Se a data voltasse
    para tras, o bisect ainda avancaria pelo menos uma amostra por volta --
    nunca trava.

    `hora_fim - 1` so' trata o fim EXATO na meia-noite, que o SRUM quase
    nunca produz: as horas dele nao terminam na hora cheia. Na captura do
    dia da sondagem terminavam em xx:38-xx:39; na copia de 60 dias o minuto
    do fim muda ao longo das semanas e aparecem todos os 60 (medido na
    revisao do ramo, 18/09/2026). A hora do SRUM que termina logo depois da
    meia-noite conta no dia NOVO, embora carregue do dia anterior tudo
    menos os minutos depois da meia-noite -- ~20 min com o fim em xx:38, ate
    quase uma hora inteira com o fim em xx:0x. Aproximacao aceita: aqui so'
    se conta em quantos dias houve medicao."""
    dias = set()

    def chave(foco):
        return dia(foco[0])

    posicao = bisect.bisect_left(focos, desde, key=lambda foco: foco[0])
    while posicao < len(focos):
        atual = chave(focos[posicao])
        dias.add(atual)
        posicao = bisect.bisect_right(focos, atual, lo=posicao, key=chave)
    # O SRUM repete a mesma `hora_fim` para cada programa: um `dia` por hora.
    horas = {registro["hora_fim"] for registro in linhas_srum if registro["entrada_s"] is not None}
    dias.update(dia(hora_fim - 1) for hora_fim in horas)
    return len(dias)


def _dias_do_periodo(desde, ate):
    """Dias LOCAIS distintos que `[desde, ate)` toca, andando dia a dia a
    partir da meia-noite de `desde`."""
    dias = set()
    instante = meia_noite(desde)
    while instante < ate:
        dias.add(dia_de(instante))
        instante += SEGUNDOS_POR_DIA
    return len(dias)


class ModeloProgramas:
    def __init__(self, conexao):
        self._conexao = conexao
        self._linhas = []
        self.primeiro_foco = None
        self.ultima_importacao = None
        self.dias_medidos = 0
        self.dias_do_periodo = 0

    def carregar(self, desde, ate):
        focos = banco.ler_foco(self._conexao, desde - SEGUNDOS_POR_HORA, ate)
        intervalos = banco.ler_sessoes(self._conexao, desde, ate)
        linhas_srum = banco.ler_srum_horas(self._conexao, desde, ate)
        self._linhas = somar_programas(focos, intervalos, linhas_srum, desde)
        self.primeiro_foco = banco.primeiro_foco(self._conexao)
        self.ultima_importacao = banco.ultima_importacao_srum(self._conexao)
        self.dias_medidos = _dias_medidos(focos, linhas_srum, desde)
        self.dias_do_periodo = _dias_do_periodo(desde, ate)

    def linhas(self):
        return list(self._linhas)
