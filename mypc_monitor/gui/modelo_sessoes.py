"""Modelo da aba Sessoes: quanto tempo ligado e quanto tempo em uso, por dia.

Sem Qt, testavel sem janela.

A conta NAO e' somar duracoes. Um intervalo de `em_uso` gravado pelo coletor
esta DENTRO de um `ligado` vindo do Event Log; somar os dois contaria o mesmo
minuto duas vezes. `ligado_s` e' a UNIAO dos intervalos de qualquer estado
MENOS a uniao dos `suspenso`, `suspenso_s` a uniao so dos `suspenso`, e
`em_uso_s` a uniao so dos `em_uso`.

Correcao de 23/10/2026 (Task 7 das correcoes da auditoria): `ligado_s` era a
uniao de TODOS os estados, inclusive `suspenso` -- uma suspensao de 48 h
dentro de um `ligado` do Event Log contava como 48 h ligada (auditoria 3-gui
C1: ~119 h de sono em "Ligado 332h03" nos 14 dias). Como todo `suspenso` esta'
dentro da uniao de todos os estados, a diferenca das duas unioes e' o tempo
acordado.

Detalhe por dia (spec 2026-10-23-aba-sessoes-detalhe, §2 e §3a.2): cada dia
traz tambem `ocioso_s`, `nao_medido_s`, `desligado_s`, `quedas`, a `faixa` de
0-24 h e as `sessoes` que tocam o dia. Tudo sai de `_detalhar_dia`, uma conta
so': a caixinha, o painel e o resumo leem os mesmos numeros, e a soma da faixa
por estado e' o total do dia.

A faixa decide cada trecho por prioridade: `suspenso` > `em_uso` > `ocioso` >
qualquer outro estado coberto (`ligado_sem_uso`). Com `suspenso` no topo,
`suspenso_s` e `ligado_s` continuam exatamente as unioes de antes; e o sono
nunca e' uso (medido em 23/10/2026 na copia do banco real: zero sobreposicao
entre `em_uso`/`ocioso` e `suspenso`, entao `em_uso_s` nao muda la').
"""

import bisect
import datetime as dt
import time

from mypc_monitor import banco, sessoes

SEGUNDOS_POR_DIA = 86400

ESTADO_LIGADO_SEM_USO = "ligado_sem_uso"
# Do mais forte para o mais fraco. O que nao estiver aqui e' ligado_sem_uso.
_PRIORIDADE_DA_FAIXA = ("suspenso", "em_uso", "ocioso")


def dia_de(timestamp):
    return dt.datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d")


def meia_noite(timestamp):
    """Instante da meia-noite local do dia em que `timestamp` cai."""
    return dt.datetime.fromtimestamp(timestamp).replace(
        hour=0, minute=0, second=0, microsecond=0
    ).timestamp()


def _limites_do_dia(dia_texto):
    inicio = dt.datetime.strptime(dia_texto, "%Y-%m-%d").timestamp()
    return inicio, inicio + SEGUNDOS_POR_DIA


def _uniao(trechos):
    """Soma o tempo COBERTO por uma lista de trechos, sem contar sobreposicao
    duas vezes."""
    total = 0.0
    fim_anterior = None
    for inicio, fim in sorted(trechos):
        if fim_anterior is None or inicio > fim_anterior:
            total += fim - inicio
            fim_anterior = fim
        elif fim > fim_anterior:
            total += fim - fim_anterior
            fim_anterior = fim
    return total


def _recortar(intervalos, inicio_dia, fim_dia):
    """`[(inicio, fim, intervalo)]`: a parte de cada intervalo que cai dentro
    do dia. Um intervalo que cruza a meia-noite pertence aos DOIS dias, cada
    um com a sua parte.

    Trecho de duracao zero fica de fora (`fim > inicio`): um crash durante a
    suspensao pode deixar um `suspenso` com inicio == fim."""
    trechos = []
    for intervalo in intervalos:
        inicio = max(intervalo["inicio"], inicio_dia)
        fim = min(intervalo["fim"], fim_dia)
        if fim > inicio:
            trechos.append((inicio, fim, intervalo))
    return trechos


def _classe_da_faixa(estado):
    if estado in _PRIORIDADE_DA_FAIXA:
        return estado
    return ESTADO_LIGADO_SEM_USO


def _faixa(trechos, inicio_dia):
    """`[(inicio_s, fim_s, estado)]` em segundos desde a meia-noite, ordenada,
    sem sobreposicao, trechos vizinhos do mesmo estado emendados. Onde nada
    cobre, nao ha trecho: e' desligado.

    `trechos` sao `(inicio, fim, classe)` ja recortados no dia."""
    eventos = []
    for inicio, fim, classe in trechos:
        eventos.append((inicio, 1, classe))
        eventos.append((fim, -1, classe))
    eventos.sort(key=lambda evento: evento[0])
    ativos = {classe: 0 for classe in _PRIORIDADE_DA_FAIXA}
    ativos[ESTADO_LIGADO_SEM_USO] = 0
    ordem = _PRIORIDADE_DA_FAIXA + (ESTADO_LIGADO_SEM_USO,)
    faixa = []
    anterior = None
    i = 0
    while i < len(eventos):
        instante = eventos[i][0]
        if anterior is not None and instante > anterior:
            estado = next((c for c in ordem if ativos[c] > 0), None)
            if estado is not None:
                inicio_s, fim_s = anterior - inicio_dia, instante - inicio_dia
                if faixa and faixa[-1][2] == estado and faixa[-1][1] == inicio_s:
                    faixa[-1] = (faixa[-1][0], fim_s, estado)
                else:
                    faixa.append((inicio_s, fim_s, estado))
        while i < len(eventos) and eventos[i][0] == instante:
            ativos[eventos[i][2]] += eventos[i][1]
            i += 1
        anterior = instante
    return faixa


def _coincide(a, b):
    return abs(a - b) < 1e-3


def _ha_suspenso_comecando_em(inicios_de_suspenso, inicio_sessao, instante):
    """Algum `suspenso` comeca em `instante`, dentro da sessao?"""
    posicao = bisect.bisect_left(inicios_de_suspenso, instante - 1e-3)
    return (
        posicao < len(inicios_de_suspenso)
        and _coincide(inicios_de_suspenso[posicao], instante)
        and inicios_de_suspenso[posicao] >= inicio_sessao
    )


def _sessoes_ligado(intervalos):
    """As sessoes `ligado` em ordem, cada uma com `aproximado`.

    `aproximado` (Task 2, spec §3a.1): uma sessao que caiu termina no ultimo
    sinal de vida; sem sinal nenhum, termina no boot seguinte -- o mesmo
    instante do inicio da sessao `ligado` seguinte. So' essa coincidencia diz
    que a hora do fim nao foi medida. Um `reinicio` tambem termina no boot
    seguinte, mas com hora propria: nao e' aproximado.

    Segundo caso (nota do controlador, revisao da Task 2): a queda durante a
    suspensao. O ultimo sinal de vida e' o "suspendeu", a sessao termina nele
    e o `suspenso` aberto fecha com duracao zero no mesmo instante. A queda
    de verdade foi em algum ponto entre o suspendeu e o boot: tambem
    aproximado. O teste e' "o fim coincide com o inicio de um `suspenso` da
    propria sessao", o que cobre o de duracao zero.
    """
    inicios_de_suspenso = sorted(
        i["inicio"] for i in intervalos if i["estado"] == "suspenso"
    )
    ligados = sorted(
        (i for i in intervalos if i["estado"] == "ligado"),
        key=lambda i: i["inicio"],
    )
    resultado = []
    for posicao, intervalo in enumerate(ligados):
        motivo = intervalo.get("motivo_fim")
        seguinte = ligados[posicao + 1] if posicao + 1 < len(ligados) else None
        aproximado = motivo == sessoes.MOTIVO_INESPERADO and (
            (seguinte is not None
             and _coincide(intervalo["fim"], seguinte["inicio"]))
            or _ha_suspenso_comecando_em(
                inicios_de_suspenso, intervalo["inicio"], intervalo["fim"]
            )
        )
        resultado.append({
            "inicio": intervalo["inicio"],
            "fim": intervalo["fim"],
            "motivo_fim": motivo,
            "aproximado": aproximado,
        })
    return resultado


def _detalhar_dia(intervalos, ligados, inicio_dia, fim_dia, ate):
    """O dia inteiro numa conta so'.

    `em_uso_s` e `ocioso_s` sao `None` se nao houve MEDICAO nenhuma. A
    distincao e' a regra 1 do projeto, e aqui ela e' o numero de manchete da
    tela: "o coletor rodou o dia inteiro e ninguem mexeu" e' `0.0`, um fato
    medido; "nao existe registro de uso deste dia" e' `None`. Na primeira
    captura desta aba, 13 dos 14 dias mostravam "Em uso 0h" porque o registro
    de uso so passou a existir naquele dia -- o grafico afirmava que a maquina
    ficou duas semanas sem ser usada.

    A cobertura e' medida por ORIGEM, nao por estado: um dia so de `ocioso`
    teve medicao e deu zero de uso. So a ausencia dos dois estados que o
    coletor grava significa que ninguem estava medindo.

    `ocioso_s` vem dos intervalos `ocioso` gravados, nunca de "ligado - em
    uso" (spec §3a.2): isso transformaria horas sem registro em ocio. O que
    sobra do ligado e' `nao_medido_s`.
    """
    todos, suspensos, classificados = [], [], []
    medido = False
    for inicio, fim, intervalo in _recortar(intervalos, inicio_dia, fim_dia):
        todos.append((inicio, fim))
        if intervalo["estado"] == "suspenso":
            suspensos.append((inicio, fim))
        if intervalo.get("origem") == sessoes.ORIGEM_COLETOR:
            medido = True
        classificados.append((inicio, fim, _classe_da_faixa(intervalo["estado"])))

    coberto_s = _uniao(todos)
    suspenso_s = _uniao(suspensos)
    # O sono nao e' "ligado": a pergunta da aba e' quanto tempo a maquina
    # ficou acordada (ver o docstring do modulo).
    ligado_s = coberto_s - suspenso_s
    faixa = _faixa(classificados, inicio_dia)

    if medido:
        em_uso_s = sum(f - i for i, f, e in faixa if e == "em_uso")
        ocioso_s = sum(f - i for i, f, e in faixa if e == "ocioso")
        nao_medido_s = max(0.0, ligado_s - em_uso_s - ocioso_s)
    else:
        em_uso_s = None
        ocioso_s = None
        nao_medido_s = max(0.0, ligado_s)

    # Hoje so' conta ate' agora: o resto do dia ainda nao aconteceu.
    limite = min(fim_dia, ate)
    desligado_s = max(0.0, (limite - inicio_dia) - coberto_s)

    # A queda pertence ao dia em que a sessao TERMINOU (o ultimo sinal de
    # vida), nao ao do boot seguinte nem ao do 6008 retroativo (spec §3).
    # `(inicio, fim]`: uma sessao que termina exatamente a meia-noite toca o
    # dia anterior, e e' nele que o aviso aparece.
    quedas = sum(
        1 for s in ligados
        if s["motivo_fim"] == sessoes.MOTIVO_INESPERADO
        and inicio_dia < s["fim"] <= fim_dia
    )
    do_dia = [
        dict(s) for s in ligados
        if s["inicio"] < fim_dia and s["fim"] > inicio_dia
    ]
    return {
        "ligado_s": ligado_s,
        "em_uso_s": em_uso_s,
        "ocioso_s": ocioso_s,
        "nao_medido_s": nao_medido_s,
        "suspenso_s": suspenso_s,
        "desligado_s": desligado_s,
        "quedas": quedas,
        "faixa": faixa,
        "sessoes": do_dia,
    }


def somar_por_dia(intervalos, desde, ate):
    """Um dicionario por dia de `desde` ate' `ate` (o "agora" da carga)."""
    ligados = _sessoes_ligado(intervalos)
    dias = []
    cursor = dt.datetime.fromtimestamp(desde).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    fim = dt.datetime.fromtimestamp(ate)
    while cursor < fim:
        dia_texto = cursor.strftime("%Y-%m-%d")
        inicio_dia, fim_dia = _limites_do_dia(dia_texto)
        dia = {"dia": dia_texto}
        dia.update(_detalhar_dia(intervalos, ligados, inicio_dia, fim_dia, ate))
        dias.append(dia)
        cursor += dt.timedelta(days=1)
    return dias


class ModeloSessoes:
    def __init__(self, conexao, relogio=None):
        self._conexao = conexao
        self._relogio = relogio if relogio is not None else time.time
        self._dias = []
        self.total_ligado_s = 0.0
        self.total_em_uso_s = 0.0
        self.total_ocioso_s = 0.0
        self.total_nao_medido_s = 0.0
        self.total_suspenso_s = 0.0
        self.total_quedas = 0
        self.dias_com_uso_medido = 0
        self.dias_ligados = 0

    def carregar(self, dias):
        """`dias` barras, e a primeira delas INTEIRA.

        O corte da consulta e a iteracao de `somar_por_dia` precisam comecar
        na MESMA meia-noite. Cortando em `agora - dias*86400` -- meio de um
        dia -- enquanto o cursor comeca na meia-noite daquele dia, o dia mais
        antigo era contado por inteiro com dados de so parte dele: um dia de
        21 h ligada apareceu como 11 h. E sobrava uma barra: `carregar(14)`
        devolvia 15 dias.

        Por isso `dias - 1`: sao `dias` meias-noites contando a de hoje.
        """
        agora = self._relogio()
        desde = meia_noite(agora - (dias - 1) * SEGUNDOS_POR_DIA)
        intervalos = banco.ler_sessoes(self._conexao, desde, agora)
        self._dias = somar_por_dia(intervalos, desde, agora)
        self.total_ligado_s = sum(d["ligado_s"] for d in self._dias)
        self.total_suspenso_s = sum(d["suspenso_s"] for d in self._dias)
        self.total_nao_medido_s = sum(d["nao_medido_s"] for d in self._dias)
        self.total_quedas = sum(d["quedas"] for d in self._dias)
        # `is not None`, nunca `if d["em_uso_s"]`: um dia de zero MEDIDO
        # conta como dia medido, e o falsy o excluiria da contagem.
        medidos = [d for d in self._dias if d["em_uso_s"] is not None]
        self.total_em_uso_s = sum(d["em_uso_s"] for d in medidos)
        self.total_ocioso_s = sum(d["ocioso_s"] for d in medidos)
        # A nota "uso medido em N de M" conta so' entre os dias em que a
        # maquina LIGOU: num dia desligado inteiro nao havia o que medir, e
        # conta-lo como "sem medicao" sugeria registro faltando (revisao da
        # Task 4: "11 de 14" no banco real, com 13/10, 14/10 e 20/10
        # desligados). `> 0`, nao falsy. Os totais nao mudam.
        ligados = [d for d in self._dias if d["ligado_s"] > 0]
        self.dias_ligados = len(ligados)
        self.dias_com_uso_medido = len(
            [d for d in ligados if d["em_uso_s"] is not None]
        )

    def dias(self):
        return list(self._dias)
