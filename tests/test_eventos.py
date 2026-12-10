import datetime as dt
import json
from pathlib import Path

import pytest

from mypc_monitor import eventos

CAPTURA = Path(__file__).parent / "dados" / "eventos-capturados.json"


def _classificado(e):
    return eventos.classificar(e["id"], e["origem"]) is not None


@pytest.fixture
def capturados():
    return json.loads(CAPTURA.read_text(encoding="utf-8"))


class EventoFalso:
    def __init__(self, id_evento, origem, quando, inserts=None):
        self.EventID = id_evento
        self.SourceName = origem
        self.TimeGenerated = dt.datetime.fromtimestamp(quando)
        self.StringInserts = None if inserts is None else tuple(inserts)


class LogFalso:
    """Duble do win32evtlog: devolve os eventos do mais novo ao mais antigo,
    como o EVENTLOG_BACKWARDS_READ de verdade."""

    def __init__(self, eventos_falsos):
        self.restantes = list(reversed(eventos_falsos))
        self.fechado = False

    def ler(self, _tamanho=None):
        if not self.restantes:
            return []
        lote, self.restantes = self.restantes[:10], self.restantes[10:]
        return lote

    def fechar(self):
        self.fechado = True


def test_classifica_os_tipos_sem_payload():
    assert eventos.classificar(12, "Microsoft-Windows-Kernel-General") == "boot"
    assert eventos.classificar(13, "Microsoft-Windows-Kernel-General") == "desligamento"
    # Sem os inserts nao da para saber o TargetState: fica o comportamento
    # antigo, suspensao.
    assert eventos.classificar(42, "Microsoft-Windows-Kernel-Power") == "suspendeu"
    assert eventos.classificar(6008, "EventLog") == "inesperado"


def test_evento_desconhecido_nao_e_classificado():
    assert eventos.classificar(999, "Qualquer") is None


def test_mascara_os_bits_altos_do_id():
    # EventID cru traz severidade nos bits altos; comparar sem mascara nunca
    # casaria. 0x8000000C tem os 16 bits baixos iguais a 12.
    assert eventos.classificar(0x8000000C, "Microsoft-Windows-Kernel-General") == "boot"


def test_a_captura_real_tem_os_tipos_esperados(capturados):
    tipos = {eventos.classificar(e["id"], e["origem"]) for e in capturados}
    assert "boot" in tipos
    assert "desligamento" in tipos
    assert "inesperado" in tipos  # esta maquina tem 3


def test_ler_devolve_do_mais_antigo_ao_mais_novo(capturados):
    falsos = [
        EventoFalso(e["id"], e["origem"], e["quando"]) for e in capturados
    ]
    log = LogFalso(falsos)
    lidos = eventos.ler(abrir_log=lambda: log)
    quando = [e["quando"] for e in lidos]
    assert quando == sorted(quando)
    # O 107 nao e' mais classificado (carimbo congelado): conta-se o que o
    # classificador aceita, nao o tamanho cru da captura.
    assert len(lidos) == sum(1 for e in capturados if _classificado(e))


def test_ler_traz_TODOS_os_eventos_dentro_da_janela(capturados):
    # Conferir so `all(quando >= corte)` seria verdade VACUA: passaria com
    # lista vazia, ou seja, com uma parada cedo demais. A contagem e' que
    # prova que nada de dentro da janela foi descartado.
    falsos = [EventoFalso(e["id"], e["origem"], e["quando"]) for e in capturados]
    corte = capturados[len(capturados) // 2]["quando"]
    esperados = sum(
        1 for e in capturados if e["quando"] >= corte and _classificado(e)
    )
    lidos = eventos.ler(desde=corte, abrir_log=lambda: LogFalso(falsos))
    assert len(lidos) == esperados
    assert all(e["quando"] >= corte for e in lidos)


def test_um_evento_com_relogio_errado_nao_corta_a_leitura(capturados):
    # O relogio do Windows pode estar errado num boot, antes do NTP. Um
    # evento com timestamp antigo no meio da leitura nao pode descartar os
    # que vem depois dele e estao dentro da janela.
    falsos = [EventoFalso(e["id"], e["origem"], e["quando"]) for e in capturados]
    corte = capturados[len(capturados) // 2]["quando"]
    intruso = EventoFalso(
        12, "Microsoft-Windows-Kernel-General", corte - 999_999
    )
    falsos.insert(len(falsos) - 2, intruso)
    esperados = sum(
        1 for e in capturados if e["quando"] >= corte and _classificado(e)
    )
    lidos = eventos.ler(desde=corte, abrir_log=lambda: LogFalso(falsos))
    assert len(lidos) == esperados


def test_maximo_limita_de_fato_o_resultado(capturados):
    falsos = [EventoFalso(e["id"], e["origem"], e["quando"]) for e in capturados]
    assert len(eventos.ler(abrir_log=lambda: LogFalso(falsos), maximo=5)) == 5


def test_empate_de_instante_sai_em_ordem_cronologica():
    # O Event Log tem resolucao de 1 segundo: um desligamento e o boot
    # seguinte podem cair no mesmo instante, e a ordem entre eles decide se
    # a sessao fecha certo na derivacao.
    instante = 1_000_000_000.0
    falsos = [
        EventoFalso(13, "Microsoft-Windows-Kernel-General", instante),
        EventoFalso(12, "Microsoft-Windows-Kernel-General", instante),
    ]
    lidos = eventos.ler(abrir_log=lambda: LogFalso(falsos))
    assert [e["tipo"] for e in lidos] == ["desligamento", "boot"]


def test_ler_fecha_o_log_mesmo_com_erro():
    log = LogFalso([])

    def ler_quebrado(_tamanho=None):
        raise OSError("log corrompido")

    log.ler = ler_quebrado
    assert eventos.ler(abrir_log=lambda: log) == []
    assert log.fechado is True


def test_ler_nao_lanca_quando_o_log_nao_abre():
    def abrir_quebrado():
        raise OSError("acesso negado")

    assert eventos.ler(abrir_log=abrir_quebrado) == []


# --- Inicializacao Rapida (desligamento hibrido). Valores de payload copiados
# da captura real `eventos-hibrido-capturado.json` (sequencia de 12/10 21:34).

KP = "Microsoft-Windows-Kernel-Power"
KB = "Microsoft-Windows-Kernel-Boot"
PT = "Microsoft-Windows-Power-Troubleshooter"
INS_42_HIBRIDO = ["6", "5", "4", "0", "1"]
INS_107_HIBRIDO = [
    "6", "5", "5", "1601-01-01T00:00:00.0000000Z",
    "1601-01-01T00:00:00.0000000Z", "0", "0",
]
INS_PT1_HIBRIDO = [
    "2026-10-13T00:34:38.8728319Z", "2026-10-16T00:06:55.8947421Z", "12152",
    "1395", "1386", "11757", "2453", "3495", "520446", "1979728129", "6", "5",
    "0", "0", "", "0", "0", "0", "", "", "94",
]


def test_42_com_TargetState_6_e_desligamento():
    # TargetState 6 = Shutdown, EffectiveState 5 = Hibernate: o desligamento
    # hibrido da Inicializacao Rapida. Todas as 25 ocorrencias desta maquina.
    assert eventos.classificar(42, KP, INS_42_HIBRIDO) == "desligamento"


def test_42_com_TargetState_4_continua_suspensao():
    assert eventos.classificar(42, KP, ["4", "4", "7", "0", "1"]) == "suspendeu"


def test_107_nunca_e_classificado():
    # O carimbo do 107 e' o relogio CONGELADO do instante em que a maquina
    # desligou (12/10 21:34:54 para uma volta em 15/10 21:06:55): ele nao
    # da a hora de nada.
    assert eventos.classificar(107, KP, INS_107_HIBRIDO) is None
    assert eventos.classificar(107, KP) is None


def test_kernel_boot_27_hibrido_e_boot_e_o_frio_nao():
    # BootType 1 = volta do desligamento hibrido (nao ha Kernel-General 12).
    # BootType 0 = boot frio, que ja tem o Kernel-General 12 no mesmo segundo:
    # contar os dois abriria uma sessao de zero segundo.
    assert eventos.classificar(27, KB, ["1", "?"]) == "boot"
    assert eventos.classificar(27, KB, ["0", " NOEXECUTE=OPTIN"]) is None
    assert eventos.classificar(27, KB) is None


# --- Reinicio. Kernel-Power 109 ("o gerenciador de energia iniciou uma
# transicao de desligamento"), insert 0 = ShutdownActionType (POWER_ACTION):
# 5 = PowerActionShutdownReset (reiniciar), 4 = PowerActionShutdown. Copia de
# 23/10: 19 com 5 (todas as 9 com User32 1074 "reiniciar" entre elas), 4 com 4
# (as 3 com 1074 "Desligar o sistema" entre elas), nenhuma no desligamento
# hibrido. Inserts reais: ['5', '0', '5'] e ['4', '0', '5'].

INS_109_REINICIO = ["5", "0", "5"]
INS_109_DESLIGAR = ["4", "0", "5"]


def test_109_com_ShutdownActionType_5_e_reinicio_no_proprio_carimbo():
    assert eventos.classificar(109, KP, INS_109_REINICIO) == "reinicio"
    assert eventos.interpretar(109, KP, INS_109_REINICIO, 123.0) == ("reinicio", 123.0)


def test_109_de_desligar_ou_sem_inserts_nao_e_classificado():
    # O desligamento completo ja e' contado pelo Kernel-General 13, 0 a 2 s
    # depois; contar o 109 tambem mudaria o instante do fim sem ganho nenhum.
    assert eventos.classificar(109, KP, INS_109_DESLIGAR) is None
    # Sem o insert nao ha como saber: fica o que o 13 disser (desligamento).
    assert eventos.classificar(109, KP) is None
    assert eventos.classificar(109, KP, ["", "0", "5"]) is None


def test_reinicio_real_de_01_10_sai_no_instante_do_109():
    # Sequencia real de 01/10/2026 (-03): User32 1074 "reiniciar" 20:21:36,
    # 109 ['5','0','5'] 20:21:50, Kernel-General 13 20:21:51, 12 20:22:10.
    capturados = json.loads(
        (Path(__file__).parent / "dados" / "eventos-hibrido-capturado.json")
        .read_text(encoding="utf-8")
    )
    falsos = [
        EventoFalso(e["id"], e["origem"], e["quando"], e["inserts"]) for e in capturados
    ]
    lidos = eventos.ler(abrir_log=lambda: LogFalso(falsos))
    inicio = dt.datetime(2026, 10, 1, 23, 21, 0, tzinfo=dt.timezone.utc).timestamp()
    trecho = [e for e in lidos if inicio <= e["quando"] < inicio + 80]
    assert trecho == [
        {"quando": inicio + 50, "tipo": "reinicio"},
        {"quando": inicio + 51, "tipo": "desligamento"},
        {"quando": inicio + 70, "tipo": "boot"},
    ]


def test_troubleshooter_de_volta_hibrida_nao_e_despertar():
    assert eventos.classificar(1, PT, INS_PT1_HIBRIDO) is None


def test_troubleshooter_de_suspensao_e_despertar_na_hora_do_payload():
    inserts = list(INS_PT1_HIBRIDO)
    inserts[10], inserts[11] = "4", "4"
    gerado = 1792109217.0
    tipo, quando = eventos.interpretar(1, PT, inserts, gerado)
    assert tipo == "acordou"
    esperado = dt.datetime(
        2026, 10, 16, 0, 6, 55, 894742, tzinfo=dt.timezone.utc
    ).timestamp()
    assert quando == pytest.approx(esperado, abs=1e-3)


def test_troubleshooter_sem_WakeTime_legivel_nao_vira_despertar():
    inserts = list(INS_PT1_HIBRIDO)
    inserts[10] = "4"
    inserts[1] = "lixo"
    assert eventos.interpretar(1, PT, inserts, 1.0) is None


def test_ler_usa_os_inserts_do_registro():
    base = 1_000_000_000.0
    falsos = [
        EventoFalso(12, "Microsoft-Windows-Kernel-General", base),
        EventoFalso(42, KP, base + 1_000, INS_42_HIBRIDO),
        EventoFalso(107, KP, base + 1_015, INS_107_HIBRIDO),
        EventoFalso(27, KB, base + 9_000, ["1", "?"]),
    ]
    lidos = eventos.ler(abrir_log=lambda: LogFalso(falsos))
    assert lidos == [
        {"quando": base, "tipo": "boot"},
        {"quando": base + 1_000, "tipo": "desligamento"},
        {"quando": base + 9_000, "tipo": "boot"},
    ]


class _Win32EvtlogFalso:
    EVENTLOG_BACKWARDS_READ = 8
    EVENTLOG_SEQUENTIAL_READ = 1

    def __init__(self):
        self.abertos = []

    def OpenEventLog(self, servidor, nome):
        self.abertos.append(("vivo", nome))
        return "h"

    def OpenBackupEventLog(self, servidor, caminho):
        self.abertos.append(("copia", caminho))
        return "h"

    def ReadEventLog(self, handle, bandeiras, deslocamento):
        return []

    def CloseEventLog(self, handle):
        pass


def test_fonte_evtx_abre_a_copia_e_o_padrao_abre_o_log_vivo(monkeypatch):
    import sys

    falso = _Win32EvtlogFalso()
    monkeypatch.setitem(sys.modules, "win32evtlog", falso)
    assert eventos.ler(fonte=r"E:\copia\System.evtx") == []
    assert eventos.ler() == []
    assert falso.abertos == [("copia", r"E:\copia\System.evtx"), ("vivo", "System")]
