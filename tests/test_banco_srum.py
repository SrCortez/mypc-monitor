import pytest

from mypc_monitor import banco

HORA = 1_000_000_020.0


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


def linha(cpu=None, enviados=None, recebidos=None, entrada=None):
    return {"cpu_ciclos": cpu, "bytes_enviados": enviados,
            "bytes_recebidos": recebidos, "entrada_s": entrada}


def test_grava_e_le_uma_hora(conexao):
    n = banco.gravar_srum_horas(conexao, {(HORA, "claude"): linha(10, 20, 30, 40)})
    assert n == 1
    assert banco.ler_srum_horas(conexao, HORA, HORA + 1) == [{
        "hora_fim": HORA, "nome": "claude", "cpu_ciclos": 10,
        "bytes_enviados": 20, "bytes_recebidos": 30, "entrada_s": 40,
    }]


def test_nulo_continua_nulo(conexao):
    banco.gravar_srum_horas(conexao, {(HORA, "claude"): linha(cpu=10)})
    lido = banco.ler_srum_horas(conexao, HORA, HORA + 1)[0]
    assert lido["entrada_s"] is None
    assert lido["bytes_enviados"] is None


def test_reimportar_sem_a_coluna_nao_apaga_o_valor_antigo(conexao):
    # Depois de 7 dias o SRUM ja nao tem `UserInputS` da hora. A importacao
    # seguinte traz a mesma hora com `entrada_s = None` -- e ela NAO pode
    # apagar o valor que a importacao anterior guardou. E' o passado que a
    # tabela existe para manter.
    banco.gravar_srum_horas(conexao, {(HORA, "claude"): linha(cpu=10, entrada=524)})
    banco.gravar_srum_horas(conexao, {(HORA, "claude"): linha(cpu=12)})
    lido = banco.ler_srum_horas(conexao, HORA, HORA + 1)[0]
    assert lido["entrada_s"] == 524
    assert lido["cpu_ciclos"] == 12


def test_ler_srum_e_semiaberto(conexao):
    banco.gravar_srum_horas(conexao, {
        (HORA, "a"): linha(cpu=1), (HORA + 3600, "b"): linha(cpu=2),
    })
    assert [l["nome"] for l in banco.ler_srum_horas(conexao, HORA, HORA + 3600)] == ["a"]


def test_gravar_srum_desfaz_tudo_se_falhar_no_meio(conexao):
    horas = {(HORA, "a"): linha(cpu=1), (HORA, "b"): {"coluna_que_nao_existe": 1}}
    with pytest.raises(Exception):
        banco.gravar_srum_horas(conexao, horas)
    assert conexao.execute("SELECT COUNT(*) FROM srum_horas").fetchone()[0] == 0


def test_importacao_comeca_rodando_e_termina(conexao):
    assert banco.ultima_importacao_srum(conexao) is None
    banco.iniciar_importacao_srum(conexao, 100.0)
    assert banco.ultima_importacao_srum(conexao)["estado"] == "rodando"
    banco.concluir_importacao_srum(conexao, 100.0, 120.0, "ok", horas=1440)
    assert banco.ultima_importacao_srum(conexao) == {
        "inicio": 100.0, "fim": 120.0, "estado": "ok",
        "etapa": None, "motivo": None, "horas": 1440,
    }


def test_ultima_importacao_e_a_mais_recente(conexao):
    banco.iniciar_importacao_srum(conexao, 100.0)
    banco.concluir_importacao_srum(conexao, 100.0, 101.0, "quarentena", "extrair", "sem privilégio de administrador")
    banco.iniciar_importacao_srum(conexao, 200.0)
    assert banco.ultima_importacao_srum(conexao)["inicio"] == 200.0


def test_cada_nome_e_resolvido_uma_vez_so(conexao, monkeypatch):
    # Revisao do ramo, 18/09/2026: resolver o nome linha a linha dentro do
    # laco de upserts segurava a trava de escrita ~3,1 s com o SRUM real
    # (47 mil chaves, poucas centenas de nomes). O coletor esperava isso.
    chamados = []
    original = banco._id_do_nome

    def contar(con, nome):
        chamados.append(nome)
        return original(con, nome)

    monkeypatch.setattr(banco, "_id_do_nome", contar)
    banco.gravar_srum_horas(conexao, {
        (HORA, "a"): linha(cpu=1), (HORA + 3600, "a"): linha(cpu=2),
        (HORA, "b"): linha(cpu=3),
    })
    assert sorted(chamados) == ["a", "b"]
    assert len(banco.ler_srum_horas(conexao, HORA, HORA + 7200)) == 3


def test_abrir_espera_ate_30_s_pela_trava(tmp_path, monkeypatch):
    vistos = []
    original = banco.sqlite3.connect

    def conectar(*args, **opcoes):
        vistos.append(opcoes)
        return original(*args, **opcoes)

    monkeypatch.setattr(banco.sqlite3, "connect", conectar)
    banco.abrir(tmp_path / "t.db").close()
    assert vistos[0].get("timeout") == 30
