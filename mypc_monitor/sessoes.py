"""Deriva intervalos de sessao a partir de eventos de energia.

Funcao pura: recebe eventos, devolve intervalos. Nao toca em banco nem em
Event Log -- e' onde moram as decisoes dificeis, e por isso precisa ser
testavel sem Windows.

Um intervalo e' um trecho de tempo com um estado. "Tempo ligado" e' a soma de
qualquer intervalo; "tempo em uso" e' a soma dos `em_uso`. Onde so existe
Event Log ha intervalos grossos de `ligado`; onde o coletor estava de pe ha
intervalos finos de `em_uso`/`ocioso`. `origem` distingue os dois.
"""

ESTADOS = ("ligado", "em_uso", "ocioso", "suspenso")

# As duas origens de um intervalo, aqui e nao em literais espalhados. Elas
# viviam repetidas em quatro arquivos (banco, coletor, modelo_sessoes e este),
# e um erro de digitacao num deles faria um dia inteiro virar `em_uso_s = None`
# em silencio -- a tela afirmaria que ninguem usou a maquina naquele dia.
ORIGEM_EVENT_LOG = "event_log"
ORIGEM_COLETOR = "coletor"

# Por que uma sessao `ligado` terminou. `None` e' a sessao em curso.
MOTIVO_DESLIGAMENTO = "desligamento"
MOTIVO_INESPERADO = "inesperado"
MOTIVO_REINICIO = "reinicio"


def _intervalo(inicio, fim, estado, motivo_fim=None):
    return {
        "inicio": float(inicio),
        "fim": float(fim),
        "estado": estado,
        "origem": ORIGEM_EVENT_LOG,
        "motivo_fim": motivo_fim,
    }


def derivar(eventos_lidos, agora, ultimo_sinal=None):
    """Intervalos `ligado`/`suspenso` a partir dos eventos de energia.

    `ultimo_sinal(inicio_da_sessao, instante_do_boot) -> float | None`
    (spec 2026-10-23, §3a.1): na producao, `banco.ultimo_sinal_de_vida`. So'
    e' consultado no boot que encontra uma sessao aberta -- a sessao que
    caiu --, e ela passa a terminar no ultimo instante em que a maquina
    comprovadamente estava de pe, nao no boot seguinte. Sem isso o tempo
    caido contava como "ligado" e a queda caia no dia do boot.

    Um valor fora de `(inicio, boot]` e' ignorado (defesa: nunca uma sessao
    negativa nem uma que atravesse o boot). Com `None` -- nenhum sinal --, o
    fim fica no boot como antes, e `fim == inicio da seguinte` e' o que diz
    que a hora e' aproximada. Um evento da propria sessao (suspendeu,
    acordou) mais tarde que o sinal tambem e' sinal de vida: o fim nunca vem
    antes dele, e um `suspenso` aberto nunca termina antes de comecar.

    `desligamento` e `reinicio` nunca consultam: tem hora propria.

    Dois casos de borda sem teste e sem ocorrencia real: reinicio que trava
    depois do Kernel-Power 109 e e' religado na tomada (sem Kernel-General 13,
    KP41 no boot seguinte) sai "reinicio", nao "inesperado"; queda durante a
    suspensao com uma amostra do coletor 1 s depois do KP42 termina poucos
    segundos apos o inicio da suspensao, sem o "~".
    """
    intervalos = []
    inicio_ligado = None
    inicio_suspenso = None
    # Ultimo evento visto DENTRO da sessao aberta (o proprio boot, ou um
    # suspendeu/acordou): piso do fim de uma queda quando ha sinal.
    ultimo_evento = None

    def fechar_ligado(fim, motivo):
        nonlocal inicio_ligado, inicio_suspenso, ultimo_evento
        if inicio_suspenso is not None:
            intervalos.append(_intervalo(inicio_suspenso, fim, "suspenso"))
            inicio_suspenso = None
        if inicio_ligado is not None:
            intervalos.append(_intervalo(inicio_ligado, fim, "ligado", motivo))
            inicio_ligado = None
        ultimo_evento = None

    def fim_da_queda(boot):
        if ultimo_sinal is None or inicio_ligado is None:
            return boot
        sinal = ultimo_sinal(inicio_ligado, boot)
        if sinal is None or not inicio_ligado < sinal <= boot:
            return boot
        return max(sinal, ultimo_evento)

    for evento in sorted(eventos_lidos, key=lambda e: e["quando"]):
        quando, tipo = evento["quando"], evento["tipo"]
        if tipo == "boot":
            # Boot com sessao aberta significa que a anterior caiu sem
            # registrar nada. O fim dela e' o ultimo sinal de vida antes
            # deste boot; sem sinal nenhum, o proprio boot.
            fechar_ligado(fim_da_queda(quando), MOTIVO_INESPERADO)
            inicio_ligado = quando
            ultimo_evento = quando
        elif tipo == "desligamento":
            fechar_ligado(quando, MOTIVO_DESLIGAMENTO)
        elif tipo == "reinicio":
            # Kernel-Power 109 de reinicio, 0 a 2 s antes do Kernel-General
            # 13: o 13 chega depois com a sessao ja fechada e nao faz nada.
            # A ordem 109-antes-do-13 NAO e' necessaria para a correcao --
            # no mesmo segundo o sort estavel pode por o 13 primeiro, a
            # sessao fecha igual e o 109 e' descartado; so' o rotulo vira
            # `desligamento`.
            fechar_ligado(quando, MOTIVO_REINICIO)
        elif tipo == "inesperado":
            # Retroativo: o 6008 descreve a queda ANTERIOR e chega segundos
            # DEPOIS do boot seguinte. Fechar aqui mataria a sessao que
            # aquele boot acabou de abrir. Quem fechou a velha foi o boot.
            pass
        elif tipo == "suspendeu":
            if inicio_ligado is not None and inicio_suspenso is None:
                inicio_suspenso = quando
                ultimo_evento = quando
        elif tipo == "acordou":
            if inicio_suspenso is not None:
                intervalos.append(_intervalo(inicio_suspenso, quando, "suspenso"))
                inicio_suspenso = None
                ultimo_evento = quando

    # Sessao em curso: fecha em `agora`, sem motivo -- ela nao terminou.
    fechar_ligado(agora, None)
    intervalos.sort(key=lambda i: i["inicio"])
    return intervalos
