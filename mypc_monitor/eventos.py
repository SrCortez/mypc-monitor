"""Le do Event Log do Windows os eventos de ligar, desligar e suspender.

E' a unica fonte capaz de contar o PASSADO: o coletor so sabe o que viu
enquanto rodava. O log System e' limitado por tamanho e rola: em 05/09/2026
cobria 19 dias; a copia de 23/10/2026 cobre de 23/08 a 23/10.

**Correcao de 23/10/2026 -- Inicializacao Rapida.** Esta maquina tem a
Inicializacao Rapida ligada (`HiberbootEnabled = 1`, o padrao do Windows), e
"Desligar" nela NAO grava o Kernel-General 13 nem, na volta, o 12. Grava um
desligamento hibrido, sondado na copia do log de 23/10 (25 ocorrencias, de
26/08 a 19/10, todas iguais):

    Kernel-Power 42   TargetState=6 (Shutdown) EffectiveState=5 (Hibernate)
                      -- carimbo CERTO: o relogio ainda vale ao desligar
    Kernel-Power 107  carimbo CONGELADO: o relogio do instante em que a
                      maquina desligou (+2 a 15 s do 42), por mais que ela
                      tenha ficado dias desligada
    Kernel-General 1  Reason=2, OldTime = o carimbo do 107, NewTime = a hora
                      verdadeira (salto de ate +71,5 h nesta maquina)
    Kernel-Boot 27    BootType=1 (volta hibrida), carimbo ja corrigido (1 s
                      depois do NewTime)
    Power-Troubleshooter 1  SleepTime/WakeTime certos no payload (UTC)

O leitor antigo classificava o 42 como "suspendeu" e o 107 como "acordou":
cada desligamento virava uma "suspensao" de segundos, e a sessao "ligado"
seguia aberta pelo tempo todo em que a maquina esteve desligada (216 h nos 25
casos). Hoje:

- 42 com TargetState 6 e' `desligamento`, no carimbo do proprio 42;
- Kernel-Boot 27 com BootType 1 e' `boot`, no carimbo dele. O BootType 0
  (boot frio) fica de fora: ele sai no mesmo segundo do Kernel-General 12,
  que ja e' o boot -- contar os dois abriria uma sessao de zero segundo. O
  BootType 2 (volta de hibernacao de verdade) tambem fica de fora: a sessao
  nao acabou, e o despertar vem do Power-Troubleshooter;
- 42 com outro TargetState (4 = S3, 5 = hibernar) continua `suspendeu`. Sem
  os inserts tambem, como antes: sem eles nao ha como saber;
- o 107 nunca e' classificado: o carimbo dele nao e' a hora de nada;
- o despertar (`acordou`) vem do Power-Troubleshooter 1 cujo TargetState
  (insert 10) NAO e' 6, no instante do WakeTime (insert 1, UTC) -- nunca no
  carimbo do evento. O de TargetState 6 e' a volta de um desligamento
  hibrido, que o Kernel-Boot 27 ja conta.

**Reinicio, sondado em 23/10/2026** na mesma copia (e no log vivo, que ate
ali tinha os mesmos registros). Todo desligamento que NAO e' hibrido --
reiniciar, ou desligar por `shutdown.exe`/winlogon -- grava, 0 a 2 s antes do
Kernel-General 13:

    Kernel-Power 109  "o gerenciador de energia iniciou uma transicao de
                      desligamento". Inserts: ShutdownActionType,
                      ShutdownEventCode, ShutdownReason. O primeiro e' um
                      POWER_ACTION: 5 = PowerActionShutdownReset (reiniciar),
                      4 = PowerActionShutdown (desligar)

Contagem na copia: 23 Kernel-General 13, e cada um tem o seu 109 0 a 2 s antes
(23 de 23); 19 com ShutdownActionType 5 e 4 com 4. O desligamento hibrido (42
TargetState 6) nunca grava o 109. Conferido contra o User32 1074, que diz a
acao pedida -- mas em TEXTO TRADUZIDO no insert 4 ("reiniciar", "Desligar o
sistema", "Desligado"), por isso nao serve de sinal: os 9 1074 "reiniciar" sao
todos seguidos de um 109 com 5; os 3 "Desligar o sistema", de um 109 com 4; os
17 "Desligado" (Iniciar > Desligar, com a Inicializacao Rapida) sao hibridos e
nao tem 109. Os outros 10 109 com 5 nao tem 1074 nenhum (reinicio pedido por
algo que nao registra o 1074) e a volta e' igual: 12 a 19 s ate o
Kernel-General 12. O intervalo entre o 13 e o 12 NAO serve: dois reinicios
desta copia (29/08 e 03/09) levaram 1h45 e 1h23 ate o boot seguinte, e um
desligar levou so 47 min.

Por isso:

- 109 com ShutdownActionType 5 e' `reinicio`, no carimbo do proprio 109 (o
  relogio vale: a maquina ainda esta de pe). O 13 que vem depois continua
  `desligamento`, e `sessoes.derivar` o recebe com a sessao ja fechada;
- 109 com 4, ou sem o insert, nao e' classificado: o 13 conta o
  desligamento, como antes. Quando nao da para saber, fica `desligamento` --
  nunca se chuta reinicio.

Nao houve nenhuma suspensao S3 nesta maquina no periodo sondado: o caminho do
`suspendeu`/`acordou` pelo Troubleshooter segue o formato do payload medido
nas voltas hibridas (mesmos campos), mas nunca viu um S3 real.

Leitura de tras para frente, parando ao passar de `desde`: varrer dezenas de
milhares de registros a cada execucao seria desperdicio. O backfill inicial
varre tudo uma vez; depois so o que chegou.
"""

import datetime as dt

KERNEL_GENERAL = "Microsoft-Windows-Kernel-General"
KERNEL_POWER = "Microsoft-Windows-Kernel-Power"
KERNEL_BOOT = "Microsoft-Windows-Kernel-Boot"
POWER_TROUBLESHOOTER = "Microsoft-Windows-Power-Troubleshooter"

# SYSTEM_POWER_STATE: 4 = S3, 5 = hibernar, 6 = desligar.
ESTADO_DESLIGADO = "6"
BOOT_HIBRIDO = "1"
# POWER_ACTION do Kernel-Power 109: 5 = PowerActionShutdownReset.
ACAO_REINICIAR = "5"

# Os que nao dependem do payload.
TIPOS = {
    (12, KERNEL_GENERAL): "boot",
    (13, KERNEL_GENERAL): "desligamento",
    (6008, "EventLog"): "inesperado",
}

FONTE_PADRAO = "System"


def _insert(inserts, indice):
    if inserts is None or len(inserts) <= indice:
        return None
    valor = inserts[indice]
    return None if valor is None else str(valor).strip()


def _utc_para_epoch(texto):
    """'2026-10-16T00:06:55.8947421Z' -> epoch. O Windows escreve 7 casas de
    fracao, uma a mais do que o `fromisoformat` aceita."""
    if texto is None or not texto.endswith("Z"):
        return None
    corpo = texto[:-1]
    if "." in corpo:
        base, fracao = corpo.split(".", 1)
        corpo = f"{base}.{fracao[:6]}"
    try:
        instante = dt.datetime.fromisoformat(corpo)
    except ValueError:
        return None
    return instante.replace(tzinfo=dt.timezone.utc).timestamp()


def interpretar(id_evento, origem, inserts, gerado):
    """Devolve `(tipo, quando)` ou `None`. `gerado` e' o carimbo do evento
    (`TimeGenerated`); `quando` so difere dele no despertar, cujo carimbo nao
    e' confiavel e a hora vem do payload.

    Os bits altos de `EventID` carregam severidade e facilidade -- comparar
    o valor cru nunca casaria com 12, 13, 42..."""
    id_evento = id_evento & 0xFFFF
    tipo = TIPOS.get((id_evento, origem))
    if tipo is not None:
        return tipo, gerado
    if origem == KERNEL_POWER and id_evento == 42:
        if _insert(inserts, 0) == ESTADO_DESLIGADO:
            return "desligamento", gerado
        return "suspendeu", gerado
    if origem == KERNEL_POWER and id_evento == 109:
        if _insert(inserts, 0) == ACAO_REINICIAR:
            return "reinicio", gerado
        return None
    if origem == KERNEL_BOOT and id_evento == 27:
        if _insert(inserts, 0) == BOOT_HIBRIDO:
            return "boot", gerado
        return None
    if origem == POWER_TROUBLESHOOTER and id_evento == 1:
        alvo = _insert(inserts, 10)
        if alvo is None or alvo == ESTADO_DESLIGADO:
            return None
        acordou = _utc_para_epoch(_insert(inserts, 1))
        if acordou is None:
            return None
        return "acordou", acordou
    return None


def classificar(id_evento, origem, inserts=None):
    resultado = interpretar(id_evento, origem, inserts, 0.0)
    return None if resultado is None else resultado[0]


def _e_arquivo(fonte):
    return str(fonte).lower().endswith(".evtx")


def _abrir_log_do_windows(fonte=FONTE_PADRAO):
    """`fonte` e' o nome de um log vivo ("System") ou o caminho de uma copia
    `.evtx` (lida com `OpenBackupEventLog`)."""
    import win32evtlog

    if _e_arquivo(fonte):
        handle = win32evtlog.OpenBackupEventLog(None, str(fonte))
    else:
        handle = win32evtlog.OpenEventLog(None, fonte)
    bandeiras = (
        win32evtlog.EVENTLOG_BACKWARDS_READ | win32evtlog.EVENTLOG_SEQUENTIAL_READ
    )

    class Log:
        def ler(self, _tamanho=None):
            return win32evtlog.ReadEventLog(handle, bandeiras, 0)

        def fechar(self):
            win32evtlog.CloseEventLog(handle)

    return Log()


def ler(desde=None, abrir_log=None, maximo=None, fonte=None):
    """Nunca lanca: log inacessivel, pywin32 ausente ou registro corrompido
    devolvem o que deu para ler ate ali.

    `fonte`: `None` (o log System vivo), outro nome de log, ou o caminho de
    uma copia `.evtx`. Ignorada quando `abrir_log` e' injetado."""
    if abrir_log is None:
        alvo = FONTE_PADRAO if fonte is None else fonte

        def abrir_log():
            return _abrir_log_do_windows(alvo)

    try:
        log = abrir_log()
    except Exception:
        return []

    achados = []
    try:
        while True:
            lote = log.ler()
            if not lote:
                break
            algum_dentro = False
            for bruto in lote:
                # A janela e' sempre pelo carimbo do registro: e' ele que
                # decide a ordem de leitura e a parada.
                gerado = bruto.TimeGenerated.timestamp()
                if desde is not None and gerado < desde:
                    continue
                algum_dentro = True
                resultado = interpretar(
                    bruto.EventID, bruto.SourceName,
                    getattr(bruto, "StringInserts", None), gerado,
                )
                if resultado is not None:
                    achados.append({"quando": resultado[1], "tipo": resultado[0]})
            # Para so quando o LOTE INTEIRO ficou fora da janela. Parar no
            # primeiro evento antigo presumiria ordem estritamente
            # decrescente -- e o relogio do Windows pode estar errado
            # justamente num boot, antes de sincronizar com o NTP, que e' o
            # tipo de evento que este modulo mais le.
            if desde is not None and not algum_dentro:
                break
            if maximo is not None and len(achados) >= maximo:
                break
    except Exception:
        pass
    finally:
        try:
            log.fechar()
        except Exception:
            pass

    # A insercao veio do mais NOVO para o mais antigo. Inverter antes de
    # ordenar faz o sort estavel manter os empates em ordem cronologica real
    # -- e o Event Log tem resolucao de 1 segundo, entao um desligamento e um
    # boot podem cair no mesmo instante, e a ordem entre eles decide se a
    # sessao fecha certo na tarefa seguinte.
    achados.reverse()
    achados.sort(key=lambda evento: evento["quando"])
    return achados[:maximo] if maximo is not None else achados
