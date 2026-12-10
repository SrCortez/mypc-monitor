import datetime as dt
import sqlite3
from pathlib import Path

import pytest

from mypc_monitor import banco, sessoes


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


def intervalo(inicio, fim, estado="ligado", origem="event_log", motivo_fim=None):
    return {"inicio": float(inicio), "fim": float(fim), "estado": estado,
            "origem": origem, "motivo_fim": motivo_fim}


def test_grava_e_le(conexao):
    banco.gravar_intervalo(conexao, intervalo(100, 200, motivo_fim="desligamento"))
    lidos = banco.ler_sessoes(conexao, 0, 300)
    assert lidos == [intervalo(100, 200, motivo_fim="desligamento")]


def test_gravar_duas_vezes_o_mesmo_nao_duplica(conexao):
    # O backfill roda a cada logon; sem isso, 20 sessoes viram 40 e depois 60.
    banco.gravar_intervalo(conexao, intervalo(100, 200))
    banco.gravar_intervalo(conexao, intervalo(100, 250))
    lidos = banco.ler_sessoes(conexao, 0, 300)
    assert len(lidos) == 1
    assert lidos[0]["fim"] == 250.0


def test_estados_diferentes_no_mesmo_inicio_coexistem(conexao):
    banco.gravar_intervalo(conexao, intervalo(100, 200, estado="ligado"))
    banco.gravar_intervalo(conexao, intervalo(100, 150, estado="em_uso"))
    assert len(banco.ler_sessoes(conexao, 0, 300)) == 2


def test_ler_pega_intervalo_que_cruza_a_borda(conexao):
    # Uma sessao que comecou antes da janela e terminou dentro dela CONTA.
    banco.gravar_intervalo(conexao, intervalo(100, 500))
    assert len(banco.ler_sessoes(conexao, 300, 400)) == 1


def test_ler_ignora_intervalo_fora_da_janela(conexao):
    banco.gravar_intervalo(conexao, intervalo(100, 200))
    assert banco.ler_sessoes(conexao, 300, 400) == []


def test_ler_ordena_por_inicio(conexao):
    for inicio in (300, 100, 200):
        banco.gravar_intervalo(conexao, intervalo(inicio, inicio + 50))
    assert [i["inicio"] for i in banco.ler_sessoes(conexao, 0, 400)] == [
        100.0, 200.0, 300.0
    ]


def test_ultimo_evento_importado(conexao):
    assert banco.ultimo_evento_importado(conexao) is None
    banco.gravar_intervalo(conexao, intervalo(100, 200))
    banco.gravar_intervalo(conexao, intervalo(300, 400))
    assert banco.ultimo_evento_importado(conexao) == 400.0


def test_ultimo_evento_importado_ignora_as_linhas_do_coletor(conexao):
    # A linha aberta do registro de uso e' reescrita a cada 5 s com
    # `fim = agora`: um `MAX(fim)` sem filtro devolve sempre "agora". Basta a
    # PRIMEIRA importacao falhar para a tentativa seguinte pedir ao Event Log
    # pouco mais de um dia em vez dos 19 que o log guarda -- e o log rola.
    banco.gravar_intervalo(conexao, intervalo(100, 200))
    banco.gravar_intervalo(
        conexao, intervalo(1000, 9999, estado="em_uso", origem="coletor")
    )
    assert banco.ultimo_evento_importado(conexao) == 200.0


def test_inicio_sessao_aberta(conexao):
    assert banco.inicio_sessao_aberta(conexao) is None
    banco.gravar_intervalo(conexao, intervalo(100, 200, motivo_fim="desligamento"))
    # Sessao fechada nao conta: `inicio_sessao_aberta` procura a EM CURSO.
    assert banco.inicio_sessao_aberta(conexao) is None
    banco.gravar_intervalo(conexao, intervalo(300, 400))
    assert banco.inicio_sessao_aberta(conexao) == 300.0


def test_inicio_sessao_aberta_so_olha_ligado(conexao):
    # Um `suspenso` tambem e' gravado com motivo_fim None. Se ele contasse, a
    # ancora da releitura pularia para dentro da sessao e perderia o boot.
    banco.gravar_intervalo(conexao, intervalo(300, 400))
    banco.gravar_intervalo(conexao, intervalo(350, 360, estado="suspenso"))
    assert banco.inicio_sessao_aberta(conexao) == 300.0


def test_podar_nao_toca_nas_sessoes(conexao):
    banco.gravar_intervalo(conexao, intervalo(100, 200))
    banco.podar(conexao, 1_000_000_000)
    assert len(banco.ler_sessoes(conexao, 0, 300)) == 1


# --- ultimo_sinal_de_vida (spec §3a.1) --------------------------------------

def _amostra(conexao, ts):
    banco.gravar(conexao, ts, {"cpu_uso": 10.0})


def test_ultimo_sinal_sem_nada_e_none(conexao):
    assert banco.ultimo_sinal_de_vida(conexao, 100.0, 500.0) is None


def test_ultimo_sinal_e_a_ultima_amostra_da_janela(conexao):
    for ts in (90.0, 150.0, 340.0, 600.0):
        _amostra(conexao, ts)
    assert banco.ultimo_sinal_de_vida(conexao, 100.0, 500.0) == 340.0


def test_ultimo_sinal_e_o_fim_do_intervalo_do_coletor_quando_e_mais_tarde(conexao):
    _amostra(conexao, 300.0)
    banco.gravar_intervalo(conexao, intervalo(200, 360.5, "ocioso", origem="coletor"))
    assert banco.ultimo_sinal_de_vida(conexao, 100.0, 500.0) == 360.5


def test_ultimo_sinal_ignora_intervalos_do_event_log(conexao):
    # A propria sessao `ligado` do Event Log vai ate o boot (ou ate `agora`):
    # contada como sinal, toda queda terminaria no boot de novo.
    _amostra(conexao, 300.0)
    banco.gravar_intervalo(conexao, intervalo(100, 500, "ligado", origem="event_log"))
    banco.gravar_intervalo(conexao, intervalo(320, 450, "suspenso", origem="event_log"))
    assert banco.ultimo_sinal_de_vida(conexao, 100.0, 500.0) == 300.0


def test_ultimo_sinal_borda_de_baixo_e_aberta(conexao):
    # Exatamente no inicio da sessao nao e' sinal de que ela durou.
    _amostra(conexao, 100.0)
    banco.gravar_intervalo(conexao, intervalo(50, 100, "em_uso", origem="coletor"))
    assert banco.ultimo_sinal_de_vida(conexao, 100.0, 500.0) is None
    _amostra(conexao, 100.25)
    assert banco.ultimo_sinal_de_vida(conexao, 100.0, 500.0) == 100.25


def test_ultimo_sinal_borda_de_cima_e_fechada(conexao):
    _amostra(conexao, 500.0)
    _amostra(conexao, 500.25)
    banco.gravar_intervalo(conexao, intervalo(450, 500.5, "em_uso", origem="coletor"))
    assert banco.ultimo_sinal_de_vida(conexao, 100.0, 500.0) == 500.0


def test_ultimo_sinal_ignora_o_intervalo_do_coletor_que_termina_depois(conexao):
    # Um intervalo que comeca antes do boot e termina depois nao pode existir
    # (o coletor reinicia no boot), mas se existisse o `fim` dele nao e' um
    # instante dentro da sessao que caiu.
    _amostra(conexao, 200.0)
    banco.gravar_intervalo(conexao, intervalo(150, 900, "em_uso", origem="coletor"))
    assert banco.ultimo_sinal_de_vida(conexao, 100.0, 500.0) == 200.0


# --- Dado real: a queda de 07/10/2026 (boot das 16:55) ----------------------

BANCO_REAL = banco.CAMINHO_PADRAO  # a pasta de dados desta instalacao (local.json)


def _banco_real_so_leitura():
    """Aberto direto em `mode=ro`, sem copia: o teste so' le, e uma copia de
    228 MB por rodada no basetemp do pytest (que guarda 3) encheria o C:."""
    if not BANCO_REAL.exists():
        pytest.skip(f"banco real ausente ({BANCO_REAL}): sem banco nesta maquina")
    return banco.abrir_leitura(BANCO_REAL)


def _no_dia(texto_inicio, texto_fim):
    return (dt.datetime.fromisoformat(texto_inicio).timestamp(),
            dt.datetime.fromisoformat(texto_fim).timestamp())


def test_queda_real_de_07_10_termina_na_ultima_amostra_antes_do_boot():
    copia = _banco_real_so_leitura()
    try:
        # Os dois boots vem das linhas do Event Log gravadas, pelo INICIO
        # (que nao se move): o da manha, que abriu a sessao que caiu, e o
        # das 16:55, que a fechou. Pelo inicio, e nao pelo fim, para o teste
        # continuar valendo depois de o conserto regravar a sessao.
        def boot_entre(a, b):
            de, ate = _no_dia(a, b)
            linhas = copia.execute(
                "SELECT inicio FROM sessoes WHERE origem = 'event_log' "
                "AND estado = 'ligado' AND inicio >= ? AND inicio < ?", (de, ate),
            ).fetchall()
            assert len(linhas) == 1, (a, b, linhas)
            return linhas[0][0]

        inicio = boot_entre("2026-10-07T07:00", "2026-10-07T08:00")
        boot = boot_entre("2026-10-07T16:50", "2026-10-07T17:00")
        eventos = [{"quando": inicio, "tipo": "boot"}, {"quando": boot, "tipo": "boot"}]
        derivadas = sessoes.derivar(
            eventos, boot + 60,
            ultimo_sinal=lambda a, b: banco.ultimo_sinal_de_vida(copia, a, b),
        )
        queda = [i for i in derivadas if i["inicio"] == inicio and i["estado"] == "ligado"]
        ultima_amostra = copia.execute(
            "SELECT MAX(timestamp) FROM amostras_5s WHERE timestamp < ?", (boot,)
        ).fetchone()[0]
    finally:
        copia.close()

    print(f"\n07/10: boot {dt.datetime.fromtimestamp(boot)} -> ultima amostra "
          f"{dt.datetime.fromtimestamp(ultima_amostra)}")
    assert ultima_amostra is not None and inicio < ultima_amostra < boot
    assert len(queda) == 1
    assert queda[0]["motivo_fim"] == sessoes.MOTIVO_INESPERADO
    assert queda[0]["fim"] == ultima_amostra
    # Medido em 23/10/2026: 15:23:43, 1 h 31 min antes do boot.
    assert boot - queda[0]["fim"] > 3600
