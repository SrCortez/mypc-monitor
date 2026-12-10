"""Resume amostras de 5 segundos em media e pico por minuto.

Funcoes puras: recebem linhas e devolvem linhas, sem tocar em banco. O que
decide -- o que fazer com ausencia -- fica testavel sem SQLite.

Media e pico IGNORAM ausencia. Tres leituras com uma vazia dao media sobre
duas, e um campo com o minuto inteiro vazio continua vazio. Preencher com
zero inventaria um dado que ninguem mediu, que e' a regra central do projeto.
"""

from mypc_monitor import campos

SEGUNDOS_POR_MINUTO = 60

COLUNAS = tuple(
    sufixo
    for nome in campos.NOMES
    for sufixo in (f"{nome}_media", f"{nome}_pico")
)


def minuto_de(timestamp):
    return int(timestamp) // SEGUNDOS_POR_MINUTO * SEGUNDOS_POR_MINUTO


def agrupar_por_minuto(linhas):
    grupos = {}
    for linha in linhas:
        grupos.setdefault(minuto_de(linha["timestamp"]), []).append(linha)
    return grupos


def resumir(linhas):
    resumo = {}
    for nome in campos.NOMES:
        # `is not None`, nunca teste de falsy: 0% de GPU e' leitura legitima.
        valores = [
            linha[nome]
            for linha in linhas
            if linha.get(nome) is not None
        ]
        if valores:
            resumo[f"{nome}_media"] = sum(valores) / len(valores)
            resumo[f"{nome}_pico"] = max(valores)
        else:
            resumo[f"{nome}_media"] = None
            resumo[f"{nome}_pico"] = None
    return resumo
