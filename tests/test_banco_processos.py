import pytest

from mypc_monitor import banco


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


LEITURA = {
    "cpu": [("chrome", 15.2), ("claude", 1.9)],
    "memoria": [("claude", 2263.0)],
    "gpu": [("ffmpeg", 90.0)],
}


def test_cria_as_tres_tabelas(conexao):
    tabelas = {
        linha[0] for linha in conexao.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    assert {"processos_nomes", "processos_5s", "processos_leituras"} <= tabelas


def test_grava_e_le_de_volta(conexao):
    banco.gravar_processos(conexao, 1000.0, LEITURA)
    lida = banco.ler_processos(conexao, 0, 2000)
    assert list(lida) == [1000.0]
    assert lida[1000.0]["cpu"] == [
        ("chrome", pytest.approx(15.2)), ("claude", pytest.approx(1.9)),
    ]
    assert lida[1000.0]["memoria"] == [("claude", pytest.approx(2263.0))]
    assert lida[1000.0]["gpu"] == [("ffmpeg", pytest.approx(90.0))]


def test_valores_sao_inteiros_escalados(conexao):
    # Regra 5 do projeto: INTEGER escalado, nunca REAL. CPU e GPU com fator
    # 100 (emenda de 16/09/2026 -- precisao de 0,01%), memoria com fator 1.
    banco.gravar_processos(conexao, 1000.0, LEITURA)
    valor = conexao.execute(
        "SELECT p.valor FROM processos_5s p "
        "JOIN processos_nomes n ON n.id = p.nome_id "
        "WHERE n.nome = 'chrome' AND p.metrica = 1"
    ).fetchone()[0]
    assert valor == 1520
    assert isinstance(valor, int)


def test_fatores_distintos_por_metrica_nao_podem_ser_trocados(conexao):
    # Valores com decimais DISTINTOS por metrica: trocar `memoria` e `gpu` de
    # `FATORES_PROCESSOS` entre si tem de derrubar este teste. Com inteiros
    # redondos (90.0, 2263.0), a troca passava em silencio.
    leitura = {
        "cpu": [("chrome", 12.34)],
        "memoria": [("claude", 512.6)],
        "gpu": [("ffmpeg", 7.89)],
    }
    banco.gravar_processos(conexao, 1000.0, leitura)

    def valor_de(nome, metrica_codigo):
        return conexao.execute(
            "SELECT p.valor FROM processos_5s p "
            "JOIN processos_nomes n ON n.id = p.nome_id "
            "WHERE n.nome = ? AND p.metrica = ?",
            (nome, metrica_codigo),
        ).fetchone()[0]

    assert valor_de("chrome", 1) == 1234
    assert valor_de("claude", 2) == 513
    assert valor_de("ffmpeg", 3) == 789


def test_valor_escalado_para_zero_nao_grava_linha(conexao):
    # Emenda de 16/09/2026: com fator 10, qualquer GPU abaixo de 0,05% virava
    # zero gravado -- a regra numero um ao contrario. Com fator 100 o corte e'
    # em 0,005%, mas o principio vale igual: nenhum zero e' gravado, o bit da
    # metrica continua aceso.
    leitura = {
        "cpu": [("fantasma", 0.001)],
        "memoria": [("fantasma", 0.4)],
        "gpu": [("fantasma", 0.001)],
    }
    banco.gravar_processos(conexao, 1000.0, leitura)
    assert conexao.execute(
        "SELECT COUNT(*) FROM processos_5s"
    ).fetchone()[0] == 0
    medidas = conexao.execute(
        "SELECT medidas FROM processos_leituras WHERE timestamp = 1000.0"
    ).fetchone()[0]
    assert medidas == 1 | 2 | 4


def test_metrica_nao_medida_volta_none_e_medida_vazia_volta_lista_vazia(conexao):
    # A regra numero um, atravessando o banco: sem `processos_leituras`,
    # "nenhuma linha de GPU" nao diria se ninguem usou ou se a leitura falhou.
    banco.gravar_processos(
        conexao, 1000.0, {"cpu": None, "memoria": [], "gpu": [("x", 1.0)]}
    )
    lida = banco.ler_processos(conexao, 0, 2000)[1000.0]
    assert lida["cpu"] is None
    assert lida["memoria"] == []
    assert lida["gpu"] == [("x", pytest.approx(1.0))]


def test_mascara_das_medidas(conexao):
    banco.gravar_processos(
        conexao, 1000.0, {"cpu": None, "memoria": [], "gpu": [("x", 1.0)]}
    )
    medidas = conexao.execute(
        "SELECT medidas FROM processos_leituras WHERE timestamp = 1000.0"
    ).fetchone()[0]
    assert medidas == 2 | 4


def test_nome_nao_duplica(conexao):
    banco.gravar_processos(conexao, 1000.0, LEITURA)
    banco.gravar_processos(conexao, 1005.0, LEITURA)
    quantos = conexao.execute(
        "SELECT COUNT(*) FROM processos_nomes WHERE nome = 'claude'"
    ).fetchone()[0]
    assert quantos == 1


def test_lista_volta_do_maior_para_o_menor_com_empate_por_nome(conexao):
    banco.gravar_processos(conexao, 1000.0, {
        "cpu": [("b", 5.0), ("a", 5.0), ("c", 9.0)], "memoria": None, "gpu": None,
    })
    lida = banco.ler_processos(conexao, 0, 2000)[1000.0]
    assert [nome for nome, _ in lida["cpu"]] == ["c", "a", "b"]


def test_gravar_a_mesma_leitura_duas_vezes_nao_duplica(conexao):
    banco.gravar_processos(conexao, 1000.0, LEITURA)
    banco.gravar_processos(conexao, 1000.0, LEITURA)
    assert conexao.execute("SELECT COUNT(*) FROM processos_5s").fetchone()[0] == 4
    assert conexao.execute(
        "SELECT COUNT(*) FROM processos_leituras"
    ).fetchone()[0] == 1


def test_instante_fora_da_janela_nao_aparece(conexao):
    banco.gravar_processos(conexao, 1000.0, LEITURA)
    assert banco.ler_processos(conexao, 2000, 3000) == {}


def test_podar_apaga_processos_antigos_e_mantem_os_novos(conexao):
    banco.gravar_processos(conexao, 100.0, LEITURA)
    banco.gravar_processos(conexao, 10_000.0, LEITURA)
    # Conferir que ha o que apagar -- sem isto o teste passaria por vacuidade.
    assert conexao.execute(
        "SELECT COUNT(*) FROM processos_5s WHERE timestamp = 100.0"
    ).fetchone()[0] == 4
    banco.podar(conexao, agora=10_000.0, retencao_s=5_000)
    instantes_5s = {
        linha[0] for linha in conexao.execute("SELECT timestamp FROM processos_5s")
    }
    instantes_leituras = {
        linha[0] for linha in conexao.execute(
            "SELECT timestamp FROM processos_leituras"
        )
    }
    assert instantes_5s == {10_000.0}
    assert instantes_leituras == {10_000.0}


class ConexaoContador:
    """Encaminha para a conexao real, mas falha numa chamada de `execute`
    especifica e registra se `rollback` foi chamado."""

    def __init__(self, real, falha_na_chamada):
        self._real = real
        self._falha_na = falha_na_chamada
        self._n = 0
        self.rollback_chamado = False

    def execute(self, *args, **kwargs):
        self._n += 1
        if self._n == self._falha_na:
            raise RuntimeError("disco fora do ar")
        return self._real.execute(*args, **kwargs)

    def commit(self):
        return self._real.commit()

    def rollback(self):
        self.rollback_chamado = True
        return self._real.rollback()


def test_rollback_desfaz_tudo_se_gravacao_falhar_no_meio(conexao):
    # Emenda de 16/09/2026: sem rollback, as linhas ja inseridas do processo
    # "a" ficariam soltas ate o commit da proxima amostra de SENSORES --
    # sobrevivendo mesmo com a leitura de PROCESSOS falha. `falha_na_chamada`
    # aponta a insercao da linha de "b" em `processos_5s` (a 6a chamada de
    # `execute`): "a" ja foi processado por inteiro (nome + linha) quando a
    # falha acontece, e e' esse trabalho que o rollback tem de desfazer.
    dublê = ConexaoContador(conexao, falha_na_chamada=6)
    leitura = {"cpu": [("a", 5.0), ("b", 10.0)], "memoria": None, "gpu": None}
    with pytest.raises(RuntimeError):
        banco.gravar_processos(dublê, 1000.0, leitura)
    assert dublê.rollback_chamado
    assert conexao.execute(
        "SELECT COUNT(*) FROM processos_5s"
    ).fetchone()[0] == 0
    assert conexao.execute(
        "SELECT COUNT(*) FROM processos_nomes"
    ).fetchone()[0] == 0
    assert conexao.execute(
        "SELECT COUNT(*) FROM processos_leituras"
    ).fetchone()[0] == 0


def test_podar_nao_apaga_nomes(conexao):
    # `LEITURA` tem tres nomes distintos: `claude` aparece em CPU e em memoria.
    banco.gravar_processos(conexao, 100.0, LEITURA)
    antes = conexao.execute("SELECT COUNT(*) FROM processos_nomes").fetchone()[0]
    banco.podar(conexao, agora=10_000.0, retencao_s=5_000)
    depois = conexao.execute("SELECT COUNT(*) FROM processos_nomes").fetchone()[0]
    assert antes == depois == 3


class ConexaoRollbackQuebrado(ConexaoContador):
    """A gravacao falha e o proprio `rollback` falha em seguida -- o caso de
    uma conexao que morreu no meio da transacao."""

    def rollback(self):
        self.rollback_chamado = True
        raise RuntimeError("banco fechado")


def test_rollback_que_falha_nao_esconde_a_causa_original(conexao):
    # O coletor roda sem console: a mensagem no log e' tudo que sobra meses
    # depois. Se o `rollback` levantar, a excecao dele nao pode substituir a
    # causa real -- um "disco fora do ar" viraria "banco fechado" no log.
    dublê = ConexaoRollbackQuebrado(conexao, falha_na_chamada=2)
    leitura = {"cpu": [("a", 5.0)], "memoria": None, "gpu": None}
    with pytest.raises(RuntimeError, match="disco fora do ar"):
        banco.gravar_processos(dublê, 1000.0, leitura)
    assert dublê.rollback_chamado


BASE = 1_000_000_020.0


def test_resumir_media_das_leituras_do_trecho(conexao):
    banco.gravar_processos(conexao, BASE, {"cpu": [("a", 10.0)], "memoria": [("a", 100.0)], "gpu": [("a", 2.0)]})
    banco.gravar_processos(conexao, BASE + 5, {"cpu": [("a", 30.0)], "memoria": [("a", 300.0)], "gpu": [("a", 4.0)]})
    resumo = banco.resumir_processos(conexao, BASE, BASE + 10, 3)
    assert resumo["leituras"] == 2
    assert resumo["cpu"] == [("a", pytest.approx(20.0))]
    assert resumo["memoria"] == [("a", pytest.approx(200.0))]
    assert resumo["gpu"] == [("a", pytest.approx(3.0))]


def test_resumir_divide_so_pelas_leituras_que_mediram_a_metrica(conexao):
    # Uma leitura com a CPU NAO medida (vao de suspensao, falha) nao pode puxar
    # a media para baixo -- seria a regra 1 ao contrario. Dividindo pelo total
    # de leituras (2), "a" daria 10; o certo e' 20.
    banco.gravar_processos(conexao, BASE, {"cpu": [("a", 20.0)], "memoria": [("a", 100.0)], "gpu": None})
    banco.gravar_processos(conexao, BASE + 5, {"cpu": None, "memoria": [("a", 100.0)], "gpu": None})
    resumo = banco.resumir_processos(conexao, BASE, BASE + 10, 3)
    assert resumo["leituras"] == 2
    assert resumo["cpu"] == [("a", pytest.approx(20.0))]


def test_resumir_processo_ausente_de_uma_leitura_conta_zero_nela(conexao):
    # A media e' um PISO: quem nao esta no top de uma leitura contribui zero
    # nela. "b" aparece em uma de duas leituras com 10 -> media 5.
    banco.gravar_processos(conexao, BASE, {"cpu": [("a", 20.0), ("b", 10.0)], "memoria": None, "gpu": None})
    banco.gravar_processos(conexao, BASE + 5, {"cpu": [("a", 20.0)], "memoria": None, "gpu": None})
    resumo = banco.resumir_processos(conexao, BASE, BASE + 10, 3)
    assert resumo["cpu"] == [("a", pytest.approx(20.0)), ("b", pytest.approx(5.0))]


def test_resumir_metrica_nunca_medida_e_none_e_medida_vazia_e_lista_vazia(conexao):
    banco.gravar_processos(conexao, BASE, {"cpu": [], "memoria": [("a", 100.0)], "gpu": None})
    resumo = banco.resumir_processos(conexao, BASE, BASE + 10, 3)
    assert resumo["cpu"] == []
    assert resumo["gpu"] is None


def test_resumir_trecho_sem_leitura_nenhuma(conexao):
    resumo = banco.resumir_processos(conexao, BASE, BASE + 10, 3)
    assert resumo == {"leituras": 0, "cpu": None, "memoria": None, "gpu": None}


def test_resumir_trecho_e_semiaberto(conexao):
    # A leitura exatamente em `ate` pertence ao PROXIMO balde -- senao o
    # instante de fronteira entraria em dois pontos vizinhos.
    banco.gravar_processos(conexao, BASE, {"cpu": [("a", 10.0)], "memoria": None, "gpu": None})
    banco.gravar_processos(conexao, BASE + 5, {"cpu": [("b", 50.0)], "memoria": None, "gpu": None})
    resumo = banco.resumir_processos(conexao, BASE, BASE + 5, 3)
    assert resumo["leituras"] == 1
    assert resumo["cpu"] == [("a", pytest.approx(10.0))]


def test_resumir_corta_em_n_e_desempata_por_nome(conexao):
    banco.gravar_processos(conexao, BASE, {
        "cpu": [("d", 1.0), ("c", 5.0), ("b", 5.0), ("a", 9.0)],
        "memoria": None, "gpu": None,
    })
    resumo = banco.resumir_processos(conexao, BASE, BASE + 5, 3)
    assert [nome for nome, _ in resumo["cpu"]] == ["a", "b", "c"]
