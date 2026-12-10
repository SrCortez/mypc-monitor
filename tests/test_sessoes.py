import json
from pathlib import Path

from mypc_monitor import eventos, sessoes

CAPTURA = Path(__file__).parent / "dados" / "eventos-capturados.json"


def ev(quando, tipo):
    return {"quando": float(quando), "tipo": tipo}


def ligados(intervalos):
    return [i for i in intervalos if i["estado"] == "ligado"]


def test_boot_e_desligamento_viram_um_ligado():
    intervalos = sessoes.derivar([ev(100, "boot"), ev(200, "desligamento")], agora=300)
    assert ligados(intervalos) == [{
        "inicio": 100.0, "fim": 200.0, "estado": "ligado",
        "origem": "event_log", "motivo_fim": "desligamento",
    }]


def test_sessao_em_curso_fecha_em_agora():
    intervalos = sessoes.derivar([ev(100, "boot")], agora=350)
    assert ligados(intervalos)[0]["fim"] == 350.0
    assert ligados(intervalos)[0]["motivo_fim"] is None


def test_inesperado_logo_apos_o_boot_nao_fecha_a_sessao_que_ele_abriu():
    # O 6008 e' retroativo: ele descreve a queda ANTERIOR e chega segundos
    # depois do boot seguinte. Quem fechou a sessao velha foi o boot.
    intervalos = sessoes.derivar(
        [ev(100, "boot"), ev(500, "boot"), ev(517, "inesperado"),
         ev(900, "desligamento")],
        agora=1000,
    )
    assert ligados(intervalos) == [
        {"inicio": 100.0, "fim": 500.0, "estado": "ligado",
         "origem": "event_log", "motivo_fim": "inesperado"},
        {"inicio": 500.0, "fim": 900.0, "estado": "ligado",
         "origem": "event_log", "motivo_fim": "desligamento"},
    ]


def test_inesperado_sozinho_nao_cria_nem_corta_intervalo():
    assert sessoes.derivar([ev(100, "inesperado")], agora=200) == []


def test_boot_seguido_de_boot_fecha_o_anterior():
    # A maquina caiu sem registrar nada: o unico sinal e' o boot seguinte.
    intervalos = sessoes.derivar([ev(100, "boot"), ev(500, "boot")], agora=600)
    primeiro = ligados(intervalos)[0]
    assert primeiro["fim"] == 500.0
    assert primeiro["motivo_fim"] == "inesperado"


def test_desligamento_sem_boot_e_descartado():
    # O log rolou e cortou o comeco: nao da para inventar quando ligou.
    assert ligados(sessoes.derivar([ev(100, "desligamento")], agora=200)) == []


def test_reinicio_fecha_a_sessao_com_motivo_reinicio_e_o_boot_abre_a_seguinte():
    # A ordem real: 109 (reinicio), Kernel-General 13 (desligamento) 1 s
    # depois, 12 (boot) ~15 s depois. O 13 chega com a sessao ja fechada.
    intervalos = ligados(sessoes.derivar(
        [ev(100, "boot"), ev(200, "reinicio"), ev(201, "desligamento"), ev(215, "boot")],
        agora=300,
    ))
    assert [(i["inicio"], i["fim"], i["motivo_fim"]) for i in intervalos] == [
        (100.0, 200.0, sessoes.MOTIVO_REINICIO),
        (215.0, 300.0, None),
    ]
    assert sessoes.MOTIVO_REINICIO == "reinicio"


def test_sem_o_sinal_de_reinicio_continua_desligamento():
    # O ambiguo (13 -> 12 sem 109 legivel) nunca vira "reiniciou".
    intervalos = ligados(sessoes.derivar(
        [ev(100, "boot"), ev(201, "desligamento"), ev(215, "boot")], agora=300,
    ))
    assert intervalos[0]["motivo_fim"] == "desligamento"


def test_reinicio_sem_sessao_aberta_e_descartado():
    assert ligados(sessoes.derivar([ev(100, "reinicio")], agora=200)) == []


def test_suspensao_vira_intervalo_proprio():
    intervalos = sessoes.derivar(
        [ev(100, "boot"), ev(200, "suspendeu"), ev(300, "acordou"),
         ev(400, "desligamento")],
        agora=500,
    )
    suspensos = [i for i in intervalos if i["estado"] == "suspenso"]
    assert suspensos == [{
        "inicio": 200.0, "fim": 300.0, "estado": "suspenso",
        "origem": "event_log", "motivo_fim": None,
    }]


def test_suspensao_sem_despertar_fecha_no_proximo_boot():
    intervalos = sessoes.derivar(
        [ev(100, "boot"), ev(200, "suspendeu"), ev(500, "boot")], agora=600
    )
    suspensos = [i for i in intervalos if i["estado"] == "suspenso"]
    assert suspensos[0]["fim"] == 500.0


def test_lista_vazia_nao_quebra():
    assert sessoes.derivar([], agora=100) == []


def test_intervalos_saem_ordenados():
    intervalos = sessoes.derivar(
        [ev(100, "boot"), ev(200, "suspendeu"), ev(300, "acordou"),
         ev(400, "desligamento")],
        agora=500,
    )
    inicios = [i["inicio"] for i in intervalos]
    assert inicios == sorted(inicios)


def test_nenhum_intervalo_tem_duracao_negativa_na_captura_real():
    capturados = json.loads(CAPTURA.read_text(encoding="utf-8"))
    lidos = [
        {"quando": e["quando"], "tipo": eventos.classificar(e["id"], e["origem"])}
        for e in capturados
    ]
    lidos = [e for e in lidos if e["tipo"] is not None]
    agora = max(e["quando"] for e in lidos) + 3600
    intervalos = sessoes.derivar(lidos, agora=agora)
    assert intervalos
    assert all(i["fim"] >= i["inicio"] for i in intervalos)


def test_cada_sessao_da_captura_real_fecha_pelo_motivo_certo():
    # Faixa larga nao serve de rede aqui: o numero de sessoes e' sempre o
    # numero de boots, com derivacao certa ou errada. O que distingue os dois
    # modelos e' COMO cada uma fecha. Sao contagens derivadas dos proprios
    # eventos, nao numeros escritos a mao.
    capturados = json.loads(CAPTURA.read_text(encoding="utf-8"))
    lidos = [
        {"quando": e["quando"], "tipo": eventos.classificar(e["id"], e["origem"])}
        for e in capturados
    ]
    lidos = [e for e in lidos if e["tipo"] is not None]
    agora = max(e["quando"] for e in lidos) + 3600
    sessoes_ligado = ligados(sessoes.derivar(lidos, agora=agora))

    def quantos(tipo):
        return sum(1 for e in lidos if e["tipo"] == tipo)

    def com_motivo(motivo):
        return sum(1 for i in sessoes_ligado if i["motivo_fim"] == motivo)

    # Toda sessao comeca num boot, e todo boot comeca uma sessao.
    assert len(sessoes_ligado) == quantos("boot")
    # Nenhum desligamento real desta captura fica orfao.
    assert com_motivo("desligamento") == quantos("desligamento")
    # Cada 6008 corresponde a exatamente uma sessao fechada por queda.
    assert com_motivo("inesperado") == quantos("inesperado")
    # Uma unica sessao em curso: a que `agora` fecha.
    assert com_motivo(None) == 1


def test_a_captura_real_nao_perde_tempo_ligado():
    # O modelo antigo (fechar no 6008) descartava 21 h em sessoes-fantasma de
    # segundos. Cobertura e duracao minima pegam isso; a contagem nao pegava.
    capturados = json.loads(CAPTURA.read_text(encoding="utf-8"))
    lidos = [
        {"quando": e["quando"], "tipo": eventos.classificar(e["id"], e["origem"])}
        for e in capturados
    ]
    lidos = [e for e in lidos if e["tipo"] is not None]
    agora = max(e["quando"] for e in lidos) + 3600
    sessoes_ligado = ligados(sessoes.derivar(lidos, agora=agora))
    horas = sum(i["fim"] - i["inicio"] for i in sessoes_ligado) / 3600
    # Medido em 06/09/2026 contra esta captura: 451,5 h. O modelo antigo dava
    # 430,1 h. Uma faixa que aceitasse os dois nao provaria nada.
    assert 445 < horas < 460
    curtas = [i for i in sessoes_ligado if i["fim"] - i["inicio"] < 60]
    assert len(curtas) <= 1, curtas


# --- Inicializacao Rapida: captura real de 23/08 a 23/10/2026, com os
# StringInserts e os eventos de mudanca de hora (ferramentas/capturar_eventos.py).

import datetime as _dt

CAPTURA_HIBRIDA = Path(__file__).parent / "dados" / "eventos-hibrido-capturado.json"
UTC = _dt.timezone.utc


class _Bruto:
    def __init__(self, e):
        self.EventID = e["id"]
        self.SourceName = e["origem"]
        self.TimeGenerated = _dt.datetime.fromtimestamp(e["quando"])
        self.StringInserts = None if e["inserts"] is None else tuple(e["inserts"])


class _Log:
    """Do mais novo para o mais antigo, em lotes, como o BACKWARDS_READ."""

    def __init__(self, capturados):
        self.restantes = [_Bruto(e) for e in reversed(capturados)]

    def ler(self, _tamanho=None):
        lote, self.restantes = self.restantes[:7], self.restantes[7:]
        return lote

    def fechar(self):
        pass


def _hibrida():
    return json.loads(CAPTURA_HIBRIDA.read_text(encoding="utf-8"))


def _derivar_hibrida(desde=None):
    capturados = _hibrida()
    lidos = eventos.ler(desde=desde, abrir_log=lambda: _Log(capturados))
    agora = max(e["quando"] for e in capturados) + 3600
    return capturados, ligados(sessoes.derivar(lidos, agora=agora))


def _utc(*partes):
    return _dt.datetime(*partes, tzinfo=UTC).timestamp()


def test_desligamento_hibrido_de_12_10_fecha_a_sessao_e_o_boot_corrigido_abre_a_outra():
    # Sequencia real: 42 (TargetState 6) em 12/10 21:34:39 -03, 107 com o
    # relogio congelado em 21:34:54, Kernel-General 1 corrigindo +71,5 h e
    # Kernel-Boot 27 (BootType 1) em 15/10 21:06:55 -03. A maquina ficou
    # desligada de 12/10 a 15/10 -- a amostras_5s tem 0 linhas em 13 e 14/10.
    _, sessoes_ligado = _derivar_hibrida()
    desligou = _utc(2026, 10, 13, 0, 34, 39)
    voltou = _utc(2026, 10, 16, 0, 6, 55)

    fecha = [s for s in sessoes_ligado if s["fim"] == desligou]
    assert len(fecha) == 1, [s for s in sessoes_ligado if s["inicio"] < voltou < s["fim"]]
    assert fecha[0]["motivo_fim"] == "desligamento"
    seguintes = [s for s in sessoes_ligado if s["inicio"] > desligou]
    assert min(s["inicio"] for s in seguintes) == voltou

    # Nenhum "ligado" em 13/10 nem em 14/10 (dias de Brasilia, -03).
    dia13, dia15 = _utc(2026, 10, 13, 3), _utc(2026, 10, 15, 3)
    assert [s for s in sessoes_ligado if s["inicio"] < dia15 and s["fim"] > dia13] == []


def test_nenhuma_sessao_atravessa_um_desligamento_hibrido():
    capturados, sessoes_ligado = _derivar_hibrida()
    hibridos = [
        e["quando"] for e in capturados
        if e["id"] == 42 and e["inserts"] and e["inserts"][0] == "6"
    ]
    assert len(hibridos) == 25  # todas as 42 desta maquina
    atravessa = [
        (t, s) for t in hibridos for s in sessoes_ligado if s["inicio"] < t < s["fim"]
    ]
    assert atravessa == []


def test_cada_sessao_da_captura_hibrida_fecha_pelo_motivo_certo():
    capturados, sessoes_ligado = _derivar_hibrida()

    def conta(origem, id_evento, primeiro=None):
        return sum(
            1 for e in capturados
            if e["origem"] == origem and e["id"] == id_evento
            and (primeiro is None or (e["inserts"] and e["inserts"][0] == primeiro))
        )

    boots_frios = conta("Microsoft-Windows-Kernel-General", 12)
    boots_hibridos = conta("Microsoft-Windows-Kernel-Boot", 27, primeiro="1")
    assert len(sessoes_ligado) == boots_frios + boots_hibridos

    def com_motivo(motivo):
        return sum(1 for s in sessoes_ligado if s["motivo_fim"] == motivo)

    assert com_motivo("inesperado") == conta("EventLog", 6008)
    assert com_motivo(None) == 1
    # O log comeca no meio de uma sessao: os primeiros registros classificados
    # sao o 109 de reinicio de 25/08 08:54:00 e o Kernel-General 13 de
    # 08:54:01, sem boot antes deles -- orfaos, como
    # `test_desligamento_sem_boot_e_descartado` manda.
    primeiro_boot = min(s["inicio"] for s in sessoes_ligado)

    def orfaos(tipo):
        return sum(
            1 for e in capturados
            if e["quando"] < primeiro_boot
            and eventos.classificar(e["id"], e["origem"], e["inserts"]) == tipo
        )

    assert orfaos("desligamento") == 1
    assert orfaos("reinicio") == 1

    # Todo 109 de reinicio e' seguido do seu 13 em ate 2 s: o 13 chega com a
    # sessao ja fechada pelo 109 e nao conta. Os 13 que sobram sao os dos 109
    # de desligar (ShutdownActionType 4) -- o orfao de 25/08 e' de reinicio.
    reinicios = [
        e["quando"] for e in capturados
        if e["id"] == 109 and e["inserts"] and e["inserts"][0] == "5"
    ]
    treze = [
        e["quando"] for e in capturados
        if e["origem"] == "Microsoft-Windows-Kernel-General" and e["id"] == 13
    ]
    assert len(reinicios) == 19
    assert all(any(0 <= t - r <= 2 for t in treze) for r in reinicios)
    assert com_motivo("reinicio") == len(reinicios) - 1 == 18
    desligamentos = (len(treze) - len(reinicios)) + conta(
        "Microsoft-Windows-Kernel-Power", 42, primeiro="6"
    )
    assert com_motivo("desligamento") == desligamentos == 4 + 25


def test_reinicio_real_de_01_10_fecha_como_reinicio_e_o_desligar_seguinte_como_desligamento():
    # 01/10/2026 (-03): 109 ['5','0','5'] 20:21:50 (reiniciar pelo Iniciar),
    # boot 20:22:10; depois 1074 "Desligar o sistema" do winlogon, 109
    # ['4','0','5'] 20:22:39 e Kernel-General 13 20:22:39, boot frio 21:09:43.
    _, sessoes_ligado = _derivar_hibrida()
    reiniciou = _utc(2026, 10, 1, 23, 21, 50)
    fecha = [s for s in sessoes_ligado if s["fim"] == reiniciou]
    assert len(fecha) == 1
    assert fecha[0]["motivo_fim"] == "reinicio"
    seguinte = min(
        (s for s in sessoes_ligado if s["inicio"] > reiniciou), key=lambda s: s["inicio"]
    )
    assert seguinte["inicio"] == _utc(2026, 10, 1, 23, 22, 10)
    assert seguinte["fim"] == _utc(2026, 10, 1, 23, 22, 39)
    assert seguinte["motivo_fim"] == "desligamento"


def test_janela_ancorada_no_inicio_da_sessao_ve_o_desligamento_hibrido():
    # O coletor le a partir do `inicio` da sessao aberta. No banco, a sessao
    # aberta em 12/10 comecou no boot frio de 07/10 16:55:09 -03 -- e foi
    # ela que atravessou 13 e 14/10 com o leitor antigo.
    _, sessoes_ligado = _derivar_hibrida(desde=_utc(2026, 10, 7, 19, 55, 9))
    primeira = sessoes_ligado[0]
    assert primeira["inicio"] == _utc(2026, 10, 7, 19, 55, 9)
    assert primeira["fim"] == _utc(2026, 10, 13, 0, 34, 39)
    assert primeira["motivo_fim"] == "desligamento"


def test_desligamento_e_reinicio_no_mesmo_segundo_nao_dao_sessao_extra():
    # Nota da revisao da Task 1: o 13 e o 109 podem sair no MESMO segundo, e
    # o sort estavel deixa o 13 primeiro. A sessao fecha como desligamento
    # (o rotulo perde o reinicio), mas nao nasce intervalo a mais: o 109
    # chega com a sessao ja fechada e e' descartado.
    intervalos = ligados(sessoes.derivar(
        [ev(100, "boot"), ev(200, "desligamento"), ev(200, "reinicio"), ev(215, "boot")],
        agora=300,
    ))
    assert len(intervalos) == 2
    assert intervalos[0]["motivo_fim"] == sessoes.MOTIVO_DESLIGAMENTO
    assert [(i["inicio"], i["fim"]) for i in intervalos] == [(100.0, 200.0), (215.0, 300.0)]


# --- A sessao que caiu termina no ultimo sinal de vida (spec §3a.1) --------

def test_sessao_que_caiu_termina_no_ultimo_sinal_de_vida():
    pedidos = []

    def ultimo_sinal(depois_de, antes_de):
        pedidos.append((depois_de, antes_de))
        return 340.0

    intervalos = ligados(sessoes.derivar(
        [ev(100, "boot"), ev(500, "boot")], agora=600, ultimo_sinal=ultimo_sinal,
    ))
    assert [(i["inicio"], i["fim"], i["motivo_fim"]) for i in intervalos] == [
        (100.0, 340.0, sessoes.MOTIVO_INESPERADO),
        (500.0, 600.0, None),
    ]
    # Perguntado sobre a sessao que caiu, e so' sobre ela.
    assert pedidos == [(100.0, 500.0)]


def test_sem_sinal_de_vida_a_sessao_que_caiu_termina_no_boot():
    intervalos = ligados(sessoes.derivar(
        [ev(100, "boot"), ev(500, "boot")], agora=600, ultimo_sinal=lambda a, b: None,
    ))
    assert (intervalos[0]["fim"], intervalos[0]["motivo_fim"]) == (500.0, sessoes.MOTIVO_INESPERADO)


def test_sinal_fora_da_sessao_e_ignorado():
    # O consultor do banco ja recorta (inicio, boot]; aqui e' a defesa, para
    # um consultor que erre nunca produzir sessao de duracao negativa ou que
    # atravesse o boot seguinte.
    for sinal in (100.0, 50.0, 500.5, 9999.0):
        intervalos = ligados(sessoes.derivar(
            [ev(100, "boot"), ev(500, "boot")], agora=600,
            ultimo_sinal=lambda a, b, s=sinal: s,
        ))
        assert intervalos[0]["fim"] == 500.0, sinal


def test_sinal_de_vida_nunca_mexe_em_desligamento_nem_reinicio():
    chamadas = []

    def ultimo_sinal(depois_de, antes_de):
        chamadas.append((depois_de, antes_de))
        return depois_de + 1

    intervalos = ligados(sessoes.derivar(
        [ev(100, "boot"), ev(200, "desligamento"), ev(300, "boot"),
         ev(400, "reinicio"), ev(401, "desligamento"), ev(415, "boot")],
        agora=600, ultimo_sinal=ultimo_sinal,
    ))
    assert [(i["inicio"], i["fim"], i["motivo_fim"]) for i in intervalos] == [
        (100.0, 200.0, sessoes.MOTIVO_DESLIGAMENTO),
        (300.0, 400.0, sessoes.MOTIVO_REINICIO),
        (415.0, 600.0, None),
    ]
    assert chamadas == []


def test_sessao_em_curso_nao_e_encurtada_pelo_sinal():
    intervalos = ligados(sessoes.derivar(
        [ev(100, "boot")], agora=600, ultimo_sinal=lambda a, b: 150.0,
    ))
    assert intervalos[0]["fim"] == 600.0


def test_suspensao_aberta_fecha_no_mesmo_instante_que_a_sessao_que_caiu():
    intervalos = sessoes.derivar(
        [ev(100, "boot"), ev(200, "suspendeu"), ev(500, "boot")], agora=600,
        ultimo_sinal=lambda a, b: 260.0,
    )
    suspenso = [i for i in intervalos if i["estado"] == "suspenso"]
    assert [(i["inicio"], i["fim"]) for i in suspenso] == [(200.0, 260.0)]
    assert ligados(intervalos)[0]["fim"] == 260.0


def test_evento_da_sessao_depois_do_sinal_tambem_e_sinal_de_vida():
    # O coletor parou as 150, mas a maquina ainda suspendeu as 200 (o
    # Kernel-Power gravou). A sessao nao pode terminar antes de um evento
    # dela mesma -- e o suspenso nao pode terminar antes de comecar.
    intervalos = sessoes.derivar(
        [ev(100, "boot"), ev(200, "suspendeu"), ev(500, "boot")], agora=600,
        ultimo_sinal=lambda a, b: 150.0,
    )
    assert ligados(intervalos)[0]["fim"] == 200.0
    suspenso = [i for i in intervalos if i["estado"] == "suspenso"]
    assert [(i["inicio"], i["fim"]) for i in suspenso] == [(200.0, 200.0)]
    assert all(i["fim"] >= i["inicio"] for i in intervalos)
