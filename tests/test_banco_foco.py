import sqlite3

import pytest

from mypc_monitor import banco

BASE = 1_000_000_020.0


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


def test_nome_com_outra_caixa_reaproveita_o_id(conexao):
    # O SRUM grava caminhos em minusculas ("programa exemplo.exe") e o
    # coletor grava "Programa Exemplo". Sem isto o mesmo programa vira dois.
    primeiro = banco._id_do_nome(conexao, "Programa Exemplo")
    assert banco._id_do_nome(conexao, "programa exemplo") == primeiro
    assert conexao.execute("SELECT COUNT(*) FROM processos_nomes").fetchone()[0] == 1


def test_nome_mantem_a_grafia_de_quem_viu_primeiro(conexao):
    banco._id_do_nome(conexao, "Programa Exemplo")
    banco._id_do_nome(conexao, "programa exemplo")
    assert conexao.execute("SELECT nome FROM processos_nomes").fetchall() == [("Programa Exemplo",)]


class ConexaoQueEsperaOImportador:
    """Reproduz, sem threads, a intercalacao entre dois PROCESSOS: o
    importador (`outra`) ja inseriu um nome e ainda nao fez commit. Uma
    LEITURA do coletor passa direto e nao ve o nome (WAL: leitor nao espera
    escritor); uma ESCRITA so' anda depois que o importador solta a trava --
    entao, na primeira escrita, o importador faz commit antes dela, que e'
    exatamente o que o `busy timeout` produz de verdade."""

    def __init__(self, real, outra):
        self._real = real
        self._outra = outra

    def execute(self, sql, *args):
        if self._outra is not None and sql.lstrip().upper().startswith("INSERT"):
            self._outra.commit()
            self._outra = None
        return self._real.execute(sql, *args)


@pytest.mark.parametrize("grafia_do_coletor", ["obs64", "OBS64"])
def test_nome_inserido_pelo_outro_processo_no_meio_nao_duplica(tmp_path, grafia_do_coletor):
    # Revisao do ramo, 18/09/2026: com SELECT-e-depois-INSERT, a mesma grafia
    # dava IntegrityError (o coletor perdia a amostra) e a outra caixa criava
    # um segundo id para o mesmo programa.
    caminho = tmp_path / "teste.db"
    importador = banco.abrir(caminho)
    coletor = banco.abrir(caminho)
    try:
        do_importador = banco._id_do_nome(importador, "obs64")  # sem commit
        do_coletor = banco._id_do_nome(
            ConexaoQueEsperaOImportador(coletor, importador), grafia_do_coletor
        )
        coletor.commit()
        assert do_coletor == do_importador
        assert coletor.execute(
            "SELECT id, nome FROM processos_nomes"
        ).fetchall() == [(do_importador, "obs64")]
    finally:
        importador.close()
        coletor.close()


def test_abrir_banco_de_antes_do_indice_cria_o_indice_e_mantem_os_nomes(tmp_path):
    caminho = tmp_path / "antigo.db"
    antigo = sqlite3.connect(caminho)
    antigo.execute(
        "CREATE TABLE processos_nomes (id INTEGER PRIMARY KEY, nome TEXT NOT NULL UNIQUE)"
    )
    antigo.executemany("INSERT INTO processos_nomes (nome) VALUES (?)", [("chrome",), ("Claude",)])
    antigo.commit()
    antigo.close()
    for _vez in range(2):
        conexao = banco.abrir(caminho)
        indices = {linha[1] for linha in conexao.execute("PRAGMA index_list(processos_nomes)")}
        assert "idx_processos_nomes_nocase" in indices
        assert banco._id_do_nome(conexao, "claude") == 2
        conexao.commit()
        assert conexao.execute("SELECT COUNT(*) FROM processos_nomes").fetchone()[0] == 2
        conexao.close()


def test_processos_com_outra_caixa_caem_no_mesmo_nome(conexao):
    banco.gravar_processos(conexao, BASE, {"cpu": [("chrome", 5.0)], "memoria": None, "gpu": None})
    banco.gravar_processos(conexao, BASE + 5, {"cpu": [("Chrome", 7.0)], "memoria": None, "gpu": None})
    lidos = banco.ler_processos(conexao, BASE, BASE + 5)
    assert lidos[BASE + 5]["cpu"] == [("chrome", pytest.approx(7.0))]


def test_grava_e_le_o_foco(conexao):
    banco.gravar_foco(conexao, BASE, "claude")
    banco.gravar_foco(conexao, BASE + 5, "chrome")
    assert banco.ler_foco(conexao, BASE, BASE + 10) == [(BASE, "claude"), (BASE + 5, "chrome")]


def test_nada_na_frente_e_linha_com_nome_nulo(conexao):
    # Linha com NULL = havia leitura e nada na frente; linha ausente = nao
    # foi lido. Regra 1.
    banco.gravar_foco(conexao, BASE, None)
    assert banco.ler_foco(conexao, BASE, BASE + 5) == [(BASE, None)]
    assert conexao.execute("SELECT COUNT(*) FROM foco_5s").fetchone()[0] == 1


def test_ler_foco_e_semiaberto(conexao):
    banco.gravar_foco(conexao, BASE, "claude")
    banco.gravar_foco(conexao, BASE + 5, "chrome")
    assert banco.ler_foco(conexao, BASE, BASE + 5) == [(BASE, "claude")]


def test_foco_usa_o_mesmo_nome_que_os_processos(conexao):
    banco.gravar_processos(conexao, BASE, {"cpu": [("claude", 5.0)], "memoria": None, "gpu": None})
    banco.gravar_foco(conexao, BASE, "Claude")
    assert conexao.execute("SELECT COUNT(*) FROM processos_nomes").fetchone()[0] == 1
    assert banco.ler_foco(conexao, BASE, BASE + 5) == [(BASE, "claude")]


def test_primeiro_foco(conexao):
    assert banco.primeiro_foco(conexao) is None
    banco.gravar_foco(conexao, BASE + 5, "chrome")
    banco.gravar_foco(conexao, BASE, "claude")
    assert banco.primeiro_foco(conexao) == BASE


def test_podar_apaga_o_foco_antigo_e_mantem_o_novo(conexao):
    banco.gravar_foco(conexao, BASE, "claude")
    banco.gravar_foco(conexao, BASE + 100, "chrome")
    banco.podar(conexao, BASE + 50, retencao_s=10)
    assert banco.ler_foco(conexao, 0, BASE + 1000) == [(BASE + 100, "chrome")]


def test_foco_5s_e_without_rowid(conexao):
    # Revisao do ramo, 18/09/2026: com `timestamp REAL PRIMARY KEY` numa
    # tabela comum o SQLite guarda a linha E um indice separado da chave.
    # Medido em 100 mil linhas sinteticas: ver o relatorio da correcao.
    sem_rowid = conexao.execute(
        "SELECT wr FROM pragma_table_list WHERE name = 'foco_5s'"
    ).fetchone()[0]
    assert sem_rowid == 1
