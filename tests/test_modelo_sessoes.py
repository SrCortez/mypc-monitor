import pytest

from mypc_monitor.gui import modelo_sessoes
from mypc_monitor import banco  # noqa: E402


def intervalo(inicio, fim, estado="ligado", origem="event_log"):
    return {"inicio": float(inicio), "fim": float(fim), "estado": estado,
            "origem": origem, "motivo_fim": None}


# 2026-09-05 00:00:00 local, calculado no teste para nao depender de fuso fixo.
import datetime as dt  # noqa: E402

MEIA_NOITE = dt.datetime(2026, 9, 5).timestamp()
HORA = 3600.0


def test_dia_de_formata_a_data_local():
    assert modelo_sessoes.dia_de(MEIA_NOITE + HORA) == "2026-09-05"


def test_soma_um_intervalo_simples():
    dias = modelo_sessoes.somar_por_dia(
        [intervalo(MEIA_NOITE + 8 * HORA, MEIA_NOITE + 12 * HORA)],
        MEIA_NOITE, MEIA_NOITE + 24 * HORA,
    )
    do_dia = [d for d in dias if d["dia"] == "2026-09-05"][0]
    assert do_dia["ligado_s"] == pytest.approx(4 * HORA)


def test_em_uso_dentro_de_ligado_nao_conta_duas_vezes():
    # A armadilha: o coletor grava `em_uso` DENTRO do `ligado` do Event Log.
    intervalos = [
        intervalo(MEIA_NOITE + 8 * HORA, MEIA_NOITE + 12 * HORA, "ligado"),
        intervalo(MEIA_NOITE + 9 * HORA, MEIA_NOITE + 10 * HORA, "em_uso", "coletor"),
    ]
    dias = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA)
    do_dia = [d for d in dias if d["dia"] == "2026-09-05"][0]
    assert do_dia["ligado_s"] == pytest.approx(4 * HORA)
    assert do_dia["em_uso_s"] == pytest.approx(1 * HORA)


def test_intervalos_de_ligado_sobrepostos_contam_uma_vez():
    intervalos = [
        intervalo(MEIA_NOITE + 8 * HORA, MEIA_NOITE + 11 * HORA),
        intervalo(MEIA_NOITE + 10 * HORA, MEIA_NOITE + 12 * HORA),
    ]
    dias = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA)
    assert dias[0]["ligado_s"] == pytest.approx(4 * HORA)


def test_intervalo_que_cruza_a_meia_noite_divide_entre_os_dois_dias():
    intervalos = [intervalo(MEIA_NOITE - 2 * HORA, MEIA_NOITE + 3 * HORA)]
    dias = modelo_sessoes.somar_por_dia(
        intervalos, MEIA_NOITE - 24 * HORA, MEIA_NOITE + 24 * HORA
    )
    quatro = [d for d in dias if d["dia"] == "2026-09-04"][0]
    cinco = [d for d in dias if d["dia"] == "2026-09-05"][0]
    assert quatro["ligado_s"] == pytest.approx(2 * HORA)
    assert cinco["ligado_s"] == pytest.approx(3 * HORA)


def test_dia_sem_intervalo_nenhum_tem_ligado_zero_e_uso_desconhecido():
    dias = modelo_sessoes.somar_por_dia([], MEIA_NOITE, MEIA_NOITE + 48 * HORA)
    assert len(dias) == 2
    # O Event Log cobre o passado inteiro: ausencia de `ligado` e' ausencia
    # de fato, e vale zero.
    assert all(d["ligado_s"] == 0 for d in dias)
    # Uso e' outra coisa: sem registro do coletor, nao sabemos.
    assert all(d["em_uso_s"] is None for d in dias)


def test_dia_com_coletor_e_sem_uso_da_zero_medido():
    # O coletor rodou e mediu ociosidade o dia inteiro. Isso e' ZERO de uso,
    # um fato -- nao "nao sei". A diferenca e' o numero de manchete da aba.
    intervalos = [
        intervalo(MEIA_NOITE + 1 * HORA, MEIA_NOITE + 20 * HORA, "ocioso",
                  origem="coletor"),
    ]
    dias = modelo_sessoes.somar_por_dia(
        intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA
    )
    assert dias[0]["em_uso_s"] == 0.0
    assert dias[0]["em_uso_s"] is not None


def test_dia_sem_coletor_nao_vira_zero_de_uso():
    # O caso real: `ligado` do Event Log existe, mas o registro de uso ainda
    # nao existia naquele dia. Zerar aqui faria a tela afirmar que a maquina
    # ficou o dia inteiro sem ser usada.
    intervalos = [
        intervalo(MEIA_NOITE + 1 * HORA, MEIA_NOITE + 20 * HORA, "ligado",
                  origem="event_log"),
    ]
    dias = modelo_sessoes.somar_por_dia(
        intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA
    )
    assert dias[0]["ligado_s"] == pytest.approx(19 * HORA)
    assert dias[0]["em_uso_s"] is None


def test_carregar_alinha_a_consulta_e_a_iteracao_na_mesma_meia_noite(tmp_path):
    # `ler_sessoes` cortava em `agora - dias*86400` (meio do dia), mas o
    # cursor de `somar_por_dia` comecava na MEIA-NOITE daquele dia. O dia mais
    # antigo era contado por inteiro com dados de so parte dele -- um dia de
    # 21 h ligada apareceu como 10 h -- e `carregar(14)` produzia 15 barras.
    from mypc_monitor import banco
    from mypc_monitor.gui.modelo_sessoes import ModeloSessoes

    conexao = banco.abrir(tmp_path / "teste.db")
    try:
        agora = dt.datetime(2026, 9, 5, 12, 0).timestamp()
        # 21 h ligada em dois dias, cada uma em dois trechos: o primeiro
        # trecho termina antes do meio-dia, que e' onde o corte desalinhado
        # caia. 22/08 e' a barra a mais que `carregar(14)` produzia, e ela
        # mostrava so 11 h das 21 -- os outros 10 h sumiam na consulta.
        for dia in ("2026-08-22", "2026-08-23"):
            base = dt.datetime.strptime(dia, "%Y-%m-%d").timestamp()
            for inicio, fim in ((1, 11), (13, 24)):
                banco.gravar_intervalo(conexao, intervalo(
                    base + inicio * HORA, base + fim * HORA
                ))

        modelo = ModeloSessoes(conexao, relogio=lambda: agora)
        modelo.carregar(14)
        dias = modelo.dias()

        assert len(dias) == 14
        # A barra truncada nao existe mais, e a mais antiga que sobra esta
        # inteira.
        assert [d["dia"] for d in dias if d["dia"] == "2026-08-22"] == []
        assert dias[0]["dia"] == "2026-08-23"
        assert dias[-1]["dia"] == "2026-09-05"
        assert dias[0]["ligado_s"] == pytest.approx(21 * HORA)
    finally:
        conexao.close()


def test_suspenso_nao_conta_como_ligado_nem_como_em_uso():
    # `suspenso` so' vem do Event Log (mypc_monitor/sessoes.py:
    # ORIGEM_EVENT_LOG = "event_log"), nunca do coletor. Para testar que ele
    # nao conta como
    # em_uso NUM DIA MEDIDO -- e nao so' num dia sem medicao nenhuma, caso ja
    # coberto por test_dia_sem_coletor_nao_vira_zero_de_uso -- o dia precisa
    # de alguma medicao real do coletor tambem.
    intervalos = [
        intervalo(MEIA_NOITE + 8 * HORA, MEIA_NOITE + 10 * HORA, "suspenso"),
        intervalo(MEIA_NOITE + 11 * HORA, MEIA_NOITE + 12 * HORA, "ocioso",
                  origem="coletor"),
    ]
    dias = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA)
    do_dia = dias[0]
    # CORRECAO DE TESTE (nota do controlador, Task 7, 23/10/2026): esta linha
    # cobrava `ligado_s == 3 h`, a uniao com as 2 h de `suspenso` -- o sono
    # contado como maquina ligada. "Ligado" agora exclui o suspenso.
    assert do_dia["ligado_s"] == pytest.approx(1 * HORA)
    assert do_dia["suspenso_s"] == pytest.approx(2 * HORA)
    assert do_dia["em_uso_s"] == 0
    assert do_dia["em_uso_s"] is not None


def test_suspensao_de_horas_dentro_de_um_ligado_nao_conta_como_ligado():
    # O caso real de 19/10 -> 21/10: o Event Log grava um `ligado` continuo
    # de ponta a ponta e, dentro dele, um `suspenso` de horas. A uniao de
    # todos os estados dava 24 h ligada num dia em que a maquina dormiu 10 h.
    intervalos = [
        intervalo(MEIA_NOITE, MEIA_NOITE + 24 * HORA, "ligado"),
        intervalo(MEIA_NOITE + 8 * HORA, MEIA_NOITE + 18 * HORA, "suspenso"),
        intervalo(MEIA_NOITE + 19 * HORA, MEIA_NOITE + 20 * HORA, "em_uso",
                  origem="coletor"),
    ]
    dias = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA)
    assert dias[0]["ligado_s"] == pytest.approx(14 * HORA)
    assert dias[0]["suspenso_s"] == pytest.approx(10 * HORA)
    assert dias[0]["em_uso_s"] == pytest.approx(1 * HORA)


def test_suspensao_que_cruza_a_meia_noite_sai_dos_dois_dias():
    amanha = MEIA_NOITE + 24 * HORA
    intervalos = [
        intervalo(MEIA_NOITE, amanha + 24 * HORA, "ligado"),
        intervalo(MEIA_NOITE + 20 * HORA, amanha + 6 * HORA, "suspenso"),
    ]
    dias = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, amanha + 24 * HORA)
    assert [d["ligado_s"] for d in dias] == [
        pytest.approx(20 * HORA), pytest.approx(18 * HORA),
    ]
    assert [d["suspenso_s"] for d in dias] == [
        pytest.approx(4 * HORA), pytest.approx(6 * HORA),
    ]


def test_carregar_soma_o_suspenso_do_periodo(tmp_path):
    from mypc_monitor import banco
    from mypc_monitor.gui.modelo_sessoes import ModeloSessoes

    conexao = banco.abrir(tmp_path / "teste.db")
    try:
        agora = MEIA_NOITE + 23 * HORA
        banco.gravar_intervalo(conexao, intervalo(MEIA_NOITE + 1 * HORA, agora))
        banco.gravar_intervalo(conexao, intervalo(
            MEIA_NOITE + 2 * HORA, MEIA_NOITE + 9 * HORA, "suspenso"
        ))
        modelo = ModeloSessoes(conexao, relogio=lambda: agora)
        modelo.carregar(14)
        assert modelo.total_suspenso_s == pytest.approx(7 * HORA)
        assert modelo.total_ligado_s == pytest.approx(15 * HORA)
    finally:
        conexao.close()


# --- Detalhe por dia (spec 2026-10-23-aba-sessoes-detalhe, Task 3) ---------

def sessao(inicio, fim, motivo_fim=None):
    linha = intervalo(inicio, fim, "ligado", "event_log")
    linha["motivo_fim"] = motivo_fim
    return linha


def o_dia(dias, texto):
    achados = [d for d in dias if d["dia"] == texto]
    assert len(achados) == 1
    return achados[0]


def soma_da_faixa(dia, estado):
    return sum(fim - inicio for inicio, fim, e in dia["faixa"] if e == estado)


def test_dia_todo_medido_nao_tem_nada_nao_medido():
    intervalos = [
        sessao(MEIA_NOITE, MEIA_NOITE + 24 * HORA, "desligamento"),
        intervalo(MEIA_NOITE, MEIA_NOITE + 10 * HORA, "em_uso", "coletor"),
        intervalo(MEIA_NOITE + 10 * HORA, MEIA_NOITE + 24 * HORA, "ocioso", "coletor"),
    ]
    dia = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA)[0]
    assert dia["ligado_s"] == pytest.approx(24 * HORA)
    assert dia["em_uso_s"] == pytest.approx(10 * HORA)
    assert dia["ocioso_s"] == pytest.approx(14 * HORA)
    assert dia["nao_medido_s"] == 0
    assert dia["desligado_s"] == 0
    assert dia["faixa"] == [
        (0.0, 10 * HORA, "em_uso"),
        (10 * HORA, 24 * HORA, "ocioso"),
    ]


def test_dia_medido_em_parte_tem_nao_medido_e_ocioso_dos_intervalos():
    # Spec §3a.2: ocioso NAO e' "ligado - em uso". As 9 h ligadas sem
    # registro do coletor sao "nao medido", e o ocioso sao as 2 h gravadas.
    intervalos = [
        sessao(MEIA_NOITE + 8 * HORA, MEIA_NOITE + 20 * HORA, "desligamento"),
        intervalo(MEIA_NOITE + 9 * HORA, MEIA_NOITE + 10 * HORA, "em_uso", "coletor"),
        intervalo(MEIA_NOITE + 10 * HORA, MEIA_NOITE + 12 * HORA, "ocioso", "coletor"),
    ]
    dia = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA)[0]
    assert dia["ligado_s"] == pytest.approx(12 * HORA)
    assert dia["em_uso_s"] == pytest.approx(1 * HORA)
    assert dia["ocioso_s"] == pytest.approx(2 * HORA)
    assert dia["nao_medido_s"] == pytest.approx(9 * HORA)
    assert dia["desligado_s"] == pytest.approx(12 * HORA)
    assert dia["faixa"] == [
        (8 * HORA, 9 * HORA, "ligado_sem_uso"),
        (9 * HORA, 10 * HORA, "em_uso"),
        (10 * HORA, 12 * HORA, "ocioso"),
        (12 * HORA, 20 * HORA, "ligado_sem_uso"),
    ]


def test_dia_sem_coletor_tem_uso_e_ocioso_desconhecidos():
    intervalos = [sessao(MEIA_NOITE + 1 * HORA, MEIA_NOITE + 20 * HORA, "desligamento")]
    dia = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA)[0]
    assert dia["em_uso_s"] is None
    assert dia["ocioso_s"] is None
    assert dia["nao_medido_s"] == pytest.approx(19 * HORA)
    assert dia["faixa"] == [(1 * HORA, 20 * HORA, "ligado_sem_uso")]


def test_dia_medido_sem_ocioso_tem_ocioso_zero_e_nao_none():
    # Regra 1 ao contrario: o coletor rodou (em_uso existe) e nao gravou
    # nenhum ocioso. Isso e' zero medido.
    intervalos = [
        sessao(MEIA_NOITE + 8 * HORA, MEIA_NOITE + 9 * HORA, "desligamento"),
        intervalo(MEIA_NOITE + 8 * HORA, MEIA_NOITE + 9 * HORA, "em_uso", "coletor"),
    ]
    dia = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA)[0]
    assert dia["ocioso_s"] == 0
    assert dia["ocioso_s"] is not None


def test_sessao_que_atravessa_a_meia_noite_aparece_inteira_nos_dois_dias():
    s = sessao(MEIA_NOITE + 20 * HORA, MEIA_NOITE + 27 * HORA, "desligamento")
    dias = modelo_sessoes.somar_por_dia([s], MEIA_NOITE, MEIA_NOITE + 48 * HORA)
    cinco, seis = o_dia(dias, "2026-09-05"), o_dia(dias, "2026-09-06")
    esperado = [{"inicio": s["inicio"], "fim": s["fim"],
                 "motivo_fim": "desligamento", "aproximado": False}]
    assert cinco["sessoes"] == esperado
    assert seis["sessoes"] == esperado
    assert cinco["faixa"] == [(20 * HORA, 24 * HORA, "ligado_sem_uso")]
    assert seis["faixa"] == [(0.0, 3 * HORA, "ligado_sem_uso")]
    assert cinco["ligado_s"] == pytest.approx(4 * HORA)
    assert seis["ligado_s"] == pytest.approx(3 * HORA)


def test_queda_conta_no_dia_em_que_a_sessao_terminou_nao_no_do_boot():
    # A sessao caiu as 23 h do dia 5 (ultimo sinal de vida); o boot seguinte
    # -- e o 6008 retroativo -- so' veio as 8 h do dia 6.
    intervalos = [
        sessao(MEIA_NOITE + 10 * HORA, MEIA_NOITE + 23 * HORA, "inesperado"),
        sessao(MEIA_NOITE + 32 * HORA, MEIA_NOITE + 40 * HORA, "desligamento"),
    ]
    dias = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 48 * HORA)
    cinco, seis = o_dia(dias, "2026-09-05"), o_dia(dias, "2026-09-06")
    assert cinco["quedas"] == 1
    assert seis["quedas"] == 0
    assert cinco["sessoes"][0]["motivo_fim"] == "inesperado"
    assert cinco["sessoes"][0]["aproximado"] is False
    # O tempo caido nao e' ligado.
    assert cinco["faixa"] == [(10 * HORA, 23 * HORA, "ligado_sem_uso")]


def test_queda_que_atravessa_a_meia_noite_conta_so_no_dia_do_fim():
    intervalos = [sessao(MEIA_NOITE + 20 * HORA, MEIA_NOITE + 26 * HORA, "inesperado")]
    dias = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 48 * HORA)
    assert [d["quedas"] for d in dias] == [0, 1]


def test_queda_sem_sinal_de_vida_termina_no_boot_e_e_aproximada():
    # Fallback da Task 2: sem sinal, o fim fica no boot seguinte -- o mesmo
    # instante do inicio da sessao seguinte.
    intervalos = [
        sessao(MEIA_NOITE + 10 * HORA, MEIA_NOITE + 15 * HORA, "inesperado"),
        sessao(MEIA_NOITE + 15 * HORA, MEIA_NOITE + 18 * HORA, "desligamento"),
    ]
    dia = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA)[0]
    assert [s["aproximado"] for s in dia["sessoes"]] == [True, False]
    assert dia["quedas"] == 1


def test_queda_durante_a_suspensao_e_aproximada():
    # Crash com a maquina dormindo: o ultimo sinal de vida e' o "suspendeu",
    # e a Task 2 fecha a sessao nele, deixando um `suspenso` de duracao zero.
    # A queda de verdade foi em algum instante entre o suspendeu e o boot.
    intervalos = [
        sessao(MEIA_NOITE + 10 * HORA, MEIA_NOITE + 15 * HORA, "inesperado"),
        intervalo(MEIA_NOITE + 15 * HORA, MEIA_NOITE + 15 * HORA, "suspenso"),
        sessao(MEIA_NOITE + 20 * HORA, MEIA_NOITE + 22 * HORA, "desligamento"),
    ]
    dia = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA)[0]
    assert [s["aproximado"] for s in dia["sessoes"]] == [True, False]
    assert dia["quedas"] == 1


def test_desligamento_que_comeca_um_suspenso_no_mesmo_instante_nao_e_aproximado():
    # So' `inesperado` tem fim inferido.
    intervalos = [
        sessao(MEIA_NOITE + 10 * HORA, MEIA_NOITE + 15 * HORA, "desligamento"),
        intervalo(MEIA_NOITE + 15 * HORA, MEIA_NOITE + 15 * HORA, "suspenso"),
    ]
    dia = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA)[0]
    assert [s["aproximado"] for s in dia["sessoes"]] == [False]


def test_em_uso_que_atravessa_um_suspenso_nao_conta_o_sono_como_uso():
    # O sono nunca e' uso: na faixa, `suspenso` vence `em_uso`, e em_uso_s
    # e' a soma da faixa -- exclui a sobreposicao.
    intervalos = [
        sessao(MEIA_NOITE + 8 * HORA, MEIA_NOITE + 14 * HORA, "desligamento"),
        intervalo(MEIA_NOITE + 9 * HORA, MEIA_NOITE + 12 * HORA, "em_uso", "coletor"),
        intervalo(MEIA_NOITE + 10 * HORA, MEIA_NOITE + 11 * HORA, "suspenso"),
    ]
    dia = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA)[0]
    assert dia["em_uso_s"] == pytest.approx(2 * HORA)
    assert dia["suspenso_s"] == pytest.approx(1 * HORA)
    assert dia["ligado_s"] == pytest.approx(5 * HORA)
    assert dia["faixa"] == [
        (8 * HORA, 9 * HORA, "ligado_sem_uso"),
        (9 * HORA, 10 * HORA, "em_uso"),
        (10 * HORA, 11 * HORA, "suspenso"),
        (11 * HORA, 12 * HORA, "em_uso"),
        (12 * HORA, 14 * HORA, "ligado_sem_uso"),
    ]
    assert dia["ligado_s"] == pytest.approx(
        dia["em_uso_s"] + dia["ocioso_s"] + dia["nao_medido_s"]
    )


def test_queda_que_termina_exatamente_a_meia_noite_fica_no_dia_anterior():
    # `(inicio_dia, fim_dia]`: a sessao toca so' o dia 5, entao a queda e a
    # linha da tabela ficam nele, e o dia 6 nao ve nada.
    fim = MEIA_NOITE + 24 * HORA
    intervalos = [sessao(MEIA_NOITE + 20 * HORA, fim, "inesperado")]
    dias = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 48 * HORA)
    cinco, seis = o_dia(dias, "2026-09-05"), o_dia(dias, "2026-09-06")
    assert cinco["quedas"] == 1
    assert [s["fim"] for s in cinco["sessoes"]] == [fim]
    assert seis["quedas"] == 0
    assert seis["sessoes"] == []


def test_reinicio_nao_e_queda_nem_aproximado():
    # O reinicio termina exatamente no boot seguinte e tem hora propria.
    intervalos = [
        sessao(MEIA_NOITE + 10 * HORA, MEIA_NOITE + 15 * HORA, "reinicio"),
        sessao(MEIA_NOITE + 15 * HORA, MEIA_NOITE + 18 * HORA, "desligamento"),
    ]
    dia = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA)[0]
    assert dia["quedas"] == 0
    assert [(s["motivo_fim"], s["aproximado"]) for s in dia["sessoes"]] == [
        ("reinicio", False), ("desligamento", False),
    ]
    assert dia["faixa"] == [(10 * HORA, 18 * HORA, "ligado_sem_uso")]


def test_dia_de_hoje_conta_desligado_so_ate_agora():
    agora = MEIA_NOITE + 15 * HORA
    intervalos = [sessao(MEIA_NOITE + 8 * HORA, agora, None)]
    dia = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, agora)[0]
    assert dia["desligado_s"] == pytest.approx(8 * HORA)
    assert dia["sessoes"][0]["motivo_fim"] is None
    assert dia["sessoes"][0]["aproximado"] is False


def test_dia_passado_conta_desligado_ate_a_meia_noite():
    intervalos = [sessao(MEIA_NOITE + 8 * HORA, MEIA_NOITE + 15 * HORA, "desligamento")]
    dias = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 30 * HORA)
    assert dias[0]["desligado_s"] == pytest.approx(17 * HORA)
    # O dia 6 vai ate' "agora" (6 h), todo desligado.
    assert dias[1]["desligado_s"] == pytest.approx(6 * HORA)


def test_suspenso_de_duracao_zero_nao_aparece_nem_quebra_a_conta():
    # Um crash durante a suspensao pode deixar `suspenso` com inicio == fim.
    intervalos = [
        sessao(MEIA_NOITE + 8 * HORA, MEIA_NOITE + 12 * HORA, "inesperado"),
        intervalo(MEIA_NOITE + 12 * HORA, MEIA_NOITE + 12 * HORA, "suspenso"),
    ]
    dia = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA)[0]
    assert dia["suspenso_s"] == 0
    assert dia["faixa"] == [(8 * HORA, 12 * HORA, "ligado_sem_uso")]
    assert dia["desligado_s"] == pytest.approx(20 * HORA)


def test_soma_da_faixa_por_estado_e_igual_aos_totais_do_dia():
    # Dia misturado: sessao que vem de ontem, suspensao no meio, uso e ocio
    # do coletor sobrepostos ao `ligado`, e uma segunda sessao a noite.
    intervalos = [
        sessao(MEIA_NOITE - 3 * HORA, MEIA_NOITE + 14 * HORA, "inesperado"),
        intervalo(MEIA_NOITE - 1 * HORA, MEIA_NOITE + 2 * HORA, "em_uso", "coletor"),
        intervalo(MEIA_NOITE + 2 * HORA, MEIA_NOITE + 3 * HORA, "ocioso", "coletor"),
        intervalo(MEIA_NOITE + 3 * HORA, MEIA_NOITE + 9 * HORA, "suspenso"),
        intervalo(MEIA_NOITE + 9 * HORA, MEIA_NOITE + 9.5 * HORA, "em_uso", "coletor"),
        sessao(MEIA_NOITE + 18 * HORA, MEIA_NOITE + 22 * HORA, "desligamento"),
        intervalo(MEIA_NOITE + 19 * HORA, MEIA_NOITE + 21 * HORA, "ocioso", "coletor"),
    ]
    dias = modelo_sessoes.somar_por_dia(intervalos, MEIA_NOITE, MEIA_NOITE + 24 * HORA)
    dia = o_dia(dias, "2026-09-05")
    assert soma_da_faixa(dia, "em_uso") == pytest.approx(dia["em_uso_s"])
    assert soma_da_faixa(dia, "ocioso") == pytest.approx(dia["ocioso_s"])
    assert soma_da_faixa(dia, "suspenso") == pytest.approx(dia["suspenso_s"])
    assert soma_da_faixa(dia, "ligado_sem_uso") == pytest.approx(dia["nao_medido_s"])
    assert dia["em_uso_s"] == pytest.approx(2.5 * HORA)
    assert dia["ocioso_s"] == pytest.approx(3 * HORA)
    assert dia["suspenso_s"] == pytest.approx(6 * HORA)
    assert dia["ligado_s"] == pytest.approx(12 * HORA)
    assert dia["nao_medido_s"] == pytest.approx(6.5 * HORA)
    assert dia["ligado_s"] == pytest.approx(
        dia["em_uso_s"] + dia["ocioso_s"] + dia["nao_medido_s"]
    )
    assert dia["desligado_s"] == pytest.approx(6 * HORA)
    assert dia["quedas"] == 1
    # Ordenada e sem sobreposicao.
    for (_, fim_a, _), (inicio_b, _, _) in zip(dia["faixa"], dia["faixa"][1:]):
        assert fim_a <= inicio_b
    assert len(dia["faixa"]) == 8


def test_carregar_totais_do_periodo_sao_a_soma_dos_dias(tmp_path):
    from mypc_monitor import banco
    from mypc_monitor.gui.modelo_sessoes import ModeloSessoes

    conexao = banco.abrir(tmp_path / "teste.db")
    try:
        ontem = MEIA_NOITE - 24 * HORA
        agora = MEIA_NOITE + 15 * HORA
        for linha in (
            # Ontem: sem coletor, uma queda.
            sessao(ontem + 8 * HORA, ontem + 12 * HORA, "inesperado"),
            # Hoje: medido em parte.
            sessao(MEIA_NOITE + 6 * HORA, agora, None),
            intervalo(MEIA_NOITE + 7 * HORA, MEIA_NOITE + 8 * HORA, "em_uso", "coletor"),
            intervalo(MEIA_NOITE + 8 * HORA, MEIA_NOITE + 10 * HORA, "ocioso", "coletor"),
            intervalo(MEIA_NOITE + 11 * HORA, MEIA_NOITE + 12 * HORA, "suspenso"),
        ):
            banco.gravar_intervalo(conexao, linha)
        modelo = ModeloSessoes(conexao, relogio=lambda: agora)
        modelo.carregar(14)
        dias = modelo.dias()
        assert len(dias) == 14
        medidos = [d for d in dias if d["em_uso_s"] is not None]
        assert modelo.total_ligado_s == pytest.approx(sum(d["ligado_s"] for d in dias))
        assert modelo.total_suspenso_s == pytest.approx(sum(d["suspenso_s"] for d in dias))
        assert modelo.total_em_uso_s == pytest.approx(sum(d["em_uso_s"] for d in medidos))
        assert modelo.total_ocioso_s == pytest.approx(sum(d["ocioso_s"] for d in medidos))
        assert modelo.total_nao_medido_s == pytest.approx(
            sum(d["nao_medido_s"] for d in dias)
        )
        assert modelo.total_quedas == sum(d["quedas"] for d in dias)
        assert modelo.dias_com_uso_medido == len(medidos)
        # E os valores, para o teste nao passar com tudo zerado.
        assert modelo.total_ligado_s == pytest.approx(4 * HORA + 8 * HORA)
        assert modelo.total_em_uso_s == pytest.approx(1 * HORA)
        assert modelo.total_ocioso_s == pytest.approx(2 * HORA)
        assert modelo.total_nao_medido_s == pytest.approx(4 * HORA + 5 * HORA)
        assert modelo.total_quedas == 1
        assert modelo.dias_com_uso_medido == 1
        # Dos 14 dias, so' ontem e hoje tiveram a maquina ligada.
        assert modelo.dias_ligados == 2
    finally:
        conexao.close()


def test_dia_desligado_inteiro_nao_conta_como_dia_sem_medicao(tmp_path):
    # Revisao da Task 4: "uso medido em 11 de 14 dias" no banco real, com
    # 13/10, 14/10 e 20/10 desligados o dia todo. Nao havia o que medir --
    # o dia desligado nao e' um dia sem medicao.
    from mypc_monitor import banco
    from mypc_monitor.gui.modelo_sessoes import ModeloSessoes

    conexao = banco.abrir(tmp_path / "teste.db")
    try:
        agora = MEIA_NOITE + 15 * HORA
        for linha in (
            sessao(MEIA_NOITE + 6 * HORA, agora, None),
            intervalo(MEIA_NOITE + 7 * HORA, MEIA_NOITE + 8 * HORA, "em_uso", "coletor"),
        ):
            banco.gravar_intervalo(conexao, linha)
        modelo = ModeloSessoes(conexao, relogio=lambda: agora)
        modelo.carregar(2)
        assert modelo.dias()[0]["ligado_s"] == 0
        assert modelo.dias_ligados == 1
        assert modelo.dias_com_uso_medido == 1
    finally:
        conexao.close()


BANCO_REAL = str(banco.CAMINHO_PADRAO)  # a pasta de dados desta instalacao (local.json)


def test_carregar_30_dias_do_banco_real_em_menos_de_300_ms():
    import os
    import sqlite3
    import statistics
    import time

    from mypc_monitor.gui.modelo_sessoes import ModeloSessoes

    if not os.path.exists(BANCO_REAL):
        pytest.skip("banco real ausente nesta maquina")
    # Copia em memoria, nunca em `tmp_path`: o banco real tem ~230 MB, o
    # pytest guarda 3 basetemps no C:, e o C: ja' chegou a 99%.
    origem = sqlite3.connect(f"file:{BANCO_REAL}?mode=ro", uri=True)
    copia = sqlite3.connect(":memory:")
    try:
        origem.backup(copia)
    finally:
        origem.close()
    try:
        modelo = ModeloSessoes(copia)
        tempos = []
        for _ in range(3):
            inicio = time.perf_counter()
            modelo.carregar(30)
            tempos.append(time.perf_counter() - inicio)
        assert len(modelo.dias()) == 30
        assert statistics.median(tempos) < 0.3
        for dia in modelo.dias():
            assert dia["ligado_s"] == pytest.approx(
                (dia["em_uso_s"] or 0) + (dia["ocioso_s"] or 0) + dia["nao_medido_s"],
                abs=1e-3,
            )
            assert soma_da_faixa(dia, "suspenso") == pytest.approx(
                dia["suspenso_s"], abs=1e-3
            )
            assert soma_da_faixa(dia, "ligado_sem_uso") == pytest.approx(
                dia["nao_medido_s"], abs=1e-3
            )
    finally:
        copia.close()
