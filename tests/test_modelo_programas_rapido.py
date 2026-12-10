"""Equivalencia das versoes rapidas da aba Programas (Task 8 das correcoes da
auditoria, 3-gui I3).

`_dias_medidos` chamava `dia_de` (um `strftime`) por amostra de foco: 390 mil
chamadas e ~1 s em "Ultimos 30 dias", medido no banco real. As referencias
abaixo sao as versoes ANTIGAS, copiadas como estavam, e o resultado novo tem
de ser IGUAL -- e' otimizacao pura, nenhum numero da tela muda.
"""

import bisect
import datetime as dt
import random

import pytest

from mypc_monitor.gui import modelo_programas as mp
from mypc_monitor.gui.modelo_programas import somar_programas
from mypc_monitor.gui.modelo_sessoes import SEGUNDOS_POR_DIA, dia_de, meia_noite

BASE = 1_000_000_020.0


def srum(hora_fim, nome, cpu=None, enviados=None, recebidos=None, entrada=None):
    return {"hora_fim": hora_fim, "nome": nome, "cpu_ciclos": cpu,
            "bytes_enviados": enviados, "bytes_recebidos": recebidos, "entrada_s": entrada}


def _dias_medidos_referencia(focos, linhas_srum, desde, dia=dia_de):
    dias = set()
    for instante, _nome in focos:
        if instante >= desde:
            dias.add(dia(instante))
    for registro in linhas_srum:
        if registro["entrada_s"] is not None:
            dias.add(dia(registro["hora_fim"] - 1))
    return len(dias)


def _somar_referencia(focos, intervalos, linhas_srum, desde):
    inicios, fins = mp._trechos_em_uso(intervalos)
    instantes = [instante for instante, _nome in focos]
    programas = {}
    uso_medido = False

    def programa(nome):
        return programas.setdefault(nome.casefold(), {
            "nome": nome, "uso_s": None, "origens": set(),
            "cpu_ciclos": None, "rede_bytes": None,
        })

    def coletor_cobre(hora_fim):
        posicao = bisect.bisect_left(instantes, hora_fim - mp.SEGUNDOS_POR_HORA)
        return posicao < len(instantes) and instantes[posicao] < hora_fim

    for instante, nome in focos:
        if instante < desde:
            continue
        uso_medido = True
        if nome is None:
            continue
        linha = programa(nome)
        posicao = bisect.bisect_right(inicios, instante) - 1
        if posicao >= 0 and instante < fins[posicao]:
            linha["uso_s"] = mp._somar(linha["uso_s"], mp.INTERVALO_PADRAO_S)
            linha["origens"].add("coletor")
    for registro in linhas_srum:
        linha = programa(registro["nome"])
        linha["cpu_ciclos"] = mp._somar(linha["cpu_ciclos"], registro["cpu_ciclos"])
        linha["rede_bytes"] = mp._somar(
            mp._somar(linha["rede_bytes"], registro["bytes_enviados"]), registro["bytes_recebidos"]
        )
        if registro["entrada_s"] is not None and not coletor_cobre(registro["hora_fim"]):
            uso_medido = True
            linha["uso_s"] = mp._somar(linha["uso_s"], registro["entrada_s"])
            linha["origens"].add("srum")
    saida = []
    for linha in programas.values():
        uso = linha["uso_s"]
        if uso is None and uso_medido:
            uso = 0.0
        ciclos = linha["cpu_ciclos"]
        saida.append({
            "nome": linha["nome"], "uso_s": uso, "origens": linha["origens"],
            "cpu_nucleo_h": None if ciclos is None else ciclos / mp.CLOCK_NOMINAL_HZ / mp.SEGUNDOS_POR_HORA,
            "rede_bytes": linha["rede_bytes"],
        })
    saida.sort(key=lambda l: (
        l["uso_s"] is None, -(l["uso_s"] if l["uso_s"] is not None else 0.0),
        -(l["cpu_nucleo_h"] if l["cpu_nucleo_h"] is not None else 0.0),
        l["nome"].casefold(),
    ))
    return saida


def _dados_sinteticos(semente, inicio, dias=5):
    """Focos de 5 s com buracos de horas, varios grudados na meia-noite
    (23:59:55 / 00:00:00 / 00:00:05), nomes com caixa diferente e None;
    SRUM com `hora_fim` exatamente na meia-noite, 1 s depois e em xx:38."""
    sorteio = random.Random(semente)
    nomes = ["chrome", "Chrome", "CHROME", "claude", "obs64", "OBS64", None]
    focos = []
    instante = inicio - 3600
    fim = inicio + dias * SEGUNDOS_POR_DIA
    while instante < fim:
        focos.append((instante, sorteio.choice(nomes)))
        instante += 5.0 if sorteio.random() > 0.002 else sorteio.uniform(600, 6 * 3600)
    for dia in range(dias + 1):
        meia = meia_noite(inicio + dia * SEGUNDOS_POR_DIA + 43200)
        focos += [(meia - 5, "claude"), (meia, "claude"), (meia + 5, "chrome")]
    focos.sort(key=lambda f: f[0])
    intervalos = []
    t = inicio - 7200
    while t < fim:
        duracao = sorteio.uniform(60, 4 * 3600)
        intervalos.append({"inicio": t, "fim": t + duracao,
                           "estado": sorteio.choice(["em_uso", "ocioso", "em_uso"]),
                           "origem": "coletor", "motivo_fim": None})
        t += duracao + sorteio.choice([0, 0, 30, -20])
    linhas_srum = []
    for hora in range(dias * 24):
        hora_fim = meia_noite(inicio) + hora * 3600 + sorteio.choice([0, 0, 1, 38 * 60])
        for nome in ("chrome", "Chrome", "claude", "svchost"):
            linhas_srum.append(srum(
                hora_fim, nome,
                cpu=sorteio.choice([None, sorteio.randint(0, 10**12)]),
                enviados=sorteio.choice([None, sorteio.randint(0, 10**6)]),
                recebidos=sorteio.choice([None, sorteio.randint(0, 10**6)]),
                entrada=sorteio.choice([None, None, sorteio.randint(0, 3600)]),
            ))
    return focos, intervalos, linhas_srum


@pytest.mark.parametrize("semente", range(6))
def test_dias_medidos_rapido_e_igual_ao_antigo(semente):
    inicio = meia_noite(BASE) + random.Random(semente).choice([0, 1, 3600 * 13.5, 86399])
    focos, _intervalos, linhas_srum = _dados_sinteticos(semente, inicio)
    for desde in (inicio, inicio + 1, meia_noite(inicio) + SEGUNDOS_POR_DIA, inicio - 3600):
        assert mp._dias_medidos(focos, linhas_srum, desde) == \
            _dias_medidos_referencia(focos, linhas_srum, desde)
    # So' a parte do SRUM, so' a do foco, e nada.
    assert mp._dias_medidos([], linhas_srum, inicio) == _dias_medidos_referencia([], linhas_srum, inicio)
    assert mp._dias_medidos(focos, [], inicio) == _dias_medidos_referencia(focos, [], inicio)
    assert mp._dias_medidos([], [], inicio) == 0


def test_dias_medidos_conta_amostras_grudadas_na_meia_noite():
    # Contagem, nao so' igualdade com a referencia: 23:59:55 e 00:00:00 sao
    # dois dias; 00:00:00 e 00:00:05, um.
    meia = meia_noite(BASE) + SEGUNDOS_POR_DIA
    assert mp._dias_medidos([(meia - 5, "a"), (meia, "a"), (meia + 5, "a")], [], meia - 5) == 2
    assert mp._dias_medidos([(meia - 5, "a"), (meia, "a"), (meia + 5, "a")], [], meia) == 1
    # SRUM: a hora que termina EXATAMENTE na meia-noite e' do dia anterior.
    assert mp._dias_medidos([], [srum(meia, "a", entrada=10)], 0) == 1
    assert mp._dias_medidos([(meia + 5, "a")], [srum(meia, "a", entrada=10)], 0) == 2


def _dia_com_horario_de_verao(instante):
    """Relogio local FALSO com duas trocas de fuso na meia-noite, como o
    horario de verao brasileiro fazia: a meia-noite de BASE+2d nao existe
    (23:59:59 -> 01:00) e a hora antes da meia-noite de BASE+4d se repete. A
    maquina nao tem horario de verao hoje, e o Windows sem `tzdata` nao deixa
    simular por zoneinfo -- entao o `dia` e' injetado."""
    meia = meia_noite(BASE)
    pula, volta = meia + 2 * SEGUNDOS_POR_DIA, meia + 4 * SEGUNDOS_POR_DIA - 3600
    deslocamento = -3 * 3600
    if pula <= instante < volta:
        deslocamento = -2 * 3600
    fuso = dt.timezone(dt.timedelta(seconds=deslocamento))
    return dt.datetime.fromtimestamp(instante, fuso).strftime("%Y-%m-%d")


@pytest.mark.parametrize("semente", range(4))
def test_dias_medidos_rapido_e_igual_ao_antigo_com_horario_de_verao(semente):
    inicio = meia_noite(BASE)
    focos, _intervalos, linhas_srum = _dados_sinteticos(semente, inicio, dias=6)
    for desde in (inicio, inicio + 2 * SEGUNDOS_POR_DIA - 1, inicio + 4 * SEGUNDOS_POR_DIA - 1800):
        assert mp._dias_medidos(focos, linhas_srum, desde, dia=_dia_com_horario_de_verao) == \
            _dias_medidos_referencia(focos, linhas_srum, desde, dia=_dia_com_horario_de_verao)


@pytest.mark.parametrize("semente", range(6))
def test_somar_programas_rapido_e_igual_ao_antigo(semente):
    inicio = meia_noite(BASE) + 3600 * 7
    focos, intervalos, linhas_srum = _dados_sinteticos(semente, inicio)
    for desde in (inicio, inicio + 1, inicio + SEGUNDOS_POR_DIA):
        assert somar_programas(focos, intervalos, linhas_srum, desde) == \
            _somar_referencia(focos, intervalos, linhas_srum, desde)
    assert somar_programas(focos, [], [], inicio) == _somar_referencia(focos, [], [], inicio)
    assert somar_programas([], intervalos, linhas_srum, inicio) == \
        _somar_referencia([], intervalos, linhas_srum, inicio)
