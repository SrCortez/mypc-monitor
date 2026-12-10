"""De QUANDO e' o que uma aba do banco mostra.

A janela fica aberta dias (premissa do projeto), e as abas Historico,
Sessoes, Programas e Armazenamento so' leem o banco ao serem escolhidas, ao
reexibir a janela e na virada do dia. Sem dizer a hora da leitura, um grafico
de "6 horas" aberto de manha e olhado a noite parecia atual (auditoria 3-gui
M7). Regra geral do projeto: ao expor um numero, dizer o que ele representa.
"""

import time


def texto_atualizado(instante):
    return "atualizado às " + time.strftime("%H:%M", time.localtime(instante))
