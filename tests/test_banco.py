import sqlite3

import pytest

from mypc_monitor import banco, campos


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


def test_abrir_cria_o_arquivo_e_a_pasta(tmp_path):
    caminho = tmp_path / "sub" / "pasta" / "teste.db"
    conexao = banco.abrir(caminho)
    conexao.close()
    assert caminho.exists()


def test_grava_e_le_de_volta(conexao):
    banco.gravar(conexao, 1000.0, {"cpu_temp": 62.4, "gpu_uso": 88.0})
    linhas = banco.ler_intervalo(conexao, 0, 2000)
    assert len(linhas) == 1
    assert linhas[0]["timestamp"] == pytest.approx(1000.0)
    assert linhas[0]["cpu_temp"] == pytest.approx(62.4)
    assert linhas[0]["gpu_uso"] == pytest.approx(88.0)


def test_campo_ausente_fica_nulo_nao_zero(conexao):
    banco.gravar(conexao, 1000.0, {"cpu_temp": 62.0})
    linha = banco.ler_intervalo(conexao, 0, 2000)[0]
    assert linha["gpu_temp"] is None


def test_valor_zero_e_gravado_como_zero(conexao):
    banco.gravar(conexao, 1000.0, {"gpu_uso": 0.0})
    linha = banco.ler_intervalo(conexao, 0, 2000)[0]
    assert linha["gpu_uso"] == 0.0


def test_ler_intervalo_respeita_os_limites_e_ordena(conexao):
    for instante in (3000.0, 1000.0, 2000.0):
        banco.gravar(conexao, instante, {"cpu_uso": 1.0})
    linhas = banco.ler_intervalo(conexao, 1500, 3500)
    assert [linha["timestamp"] for linha in linhas] == [2000.0, 3000.0]


def test_ler_intervalo_vazio_devolve_lista(conexao):
    assert banco.ler_intervalo(conexao, 0, 100) == []


def test_podar_apaga_o_que_passou_da_retencao(conexao):
    agora = 1_000_000.0
    banco.gravar(conexao, agora - banco.RETENCAO_5S_S - 10, {"cpu_uso": 1.0})
    banco.gravar(conexao, agora - 10, {"cpu_uso": 2.0})
    apagadas = banco.podar(conexao, agora)
    assert apagadas == 1
    assert len(banco.ler_intervalo(conexao, 0, agora)) == 1


def test_podar_preserva_a_amostra_exatamente_no_limite(conexao):
    # A regra e' `< agora - retencao`: a amostra que cai exatamente no limite
    # ainda esta dentro da janela e nao pode sumir.
    #
    # `agora` precisa ser um epoch REALISTA. Com um valor pequeno (1_000_000),
    # `agora - RETENCAO_5S_S` fica negativo, e a leitura de conferencia --
    # que consulta a janela [0, agora] -- nao acharia a amostra mesmo com a
    # poda correta. O teste falharia por um motivo que nao e' o que ele testa.
    agora = 2_000_000_000.0
    banco.gravar(conexao, agora - banco.RETENCAO_5S_S, {"cpu_uso": 1.0})
    assert banco.podar(conexao, agora) == 0
    assert len(banco.ler_intervalo(conexao, 0, agora)) == 1


def test_abre_em_modo_wal(conexao):
    # Coletor escreve 24/7 enquanto a interface le: sem WAL um bloqueia o outro.
    modo = conexao.execute("PRAGMA journal_mode").fetchone()[0]
    assert modo.lower() == "wal"


def test_abre_com_synchronous_normal(conexao):
    # 1 = NORMAL. E' o par recomendado do WAL: sem fsync por commit.
    assert conexao.execute("PRAGMA synchronous").fetchone()[0] == 1


def test_avisa_quando_nao_consegue_entrar_em_wal(tmp_path, monkeypatch, capsys):
    # A troca para WAL falha em silencio se outra conexao segura o arquivo.
    # Simulamos forcando o PRAGMA a devolver o modo antigo.
    #
    # NOTA: `sqlite3.Connection` e' um tipo imutavel neste build de Python
    # (3.12.10) -- `monkeypatch.setattr(sqlite3.Connection, "execute", ...)`
    # falha com `TypeError: cannot set 'execute' attribute of immutable
    # type`, antes mesmo de chegar no assert. Contornado com uma subclasse
    # via `factory=` de `sqlite3.connect` (subclasses aceitam sobrescrever
    # metodos normalmente); o efeito no teste e' o mesmo, forcar o PRAGMA de
    # WAL a devolver o modo antigo.
    class ConexaoFalsaSemWal(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql == "PRAGMA journal_mode=WAL":
                return sqlite3.Connection.execute(self, "PRAGMA journal_mode=delete")
            return sqlite3.Connection.execute(self, sql, *args)

    connect_original = sqlite3.connect

    def connect_falso(caminho, *args, **kwargs):
        return connect_original(caminho, *args, factory=ConexaoFalsaSemWal, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect_falso)
    conexao = banco.abrir(tmp_path / "sem-wal.db")
    conexao.close()
    assert "WAL" in capsys.readouterr().err


def test_grava_como_inteiro_nao_como_real(conexao):
    banco.gravar(conexao, 1000.0, {"cpu_temp": 62.4})
    cru = conexao.execute("SELECT cpu_temp FROM amostras_5s").fetchone()[0]
    assert cru == 624
    assert isinstance(cru, int)


def test_timestamp_repetido_nao_duplica(conexao):
    banco.gravar(conexao, 1000.0, {"cpu_uso": 1.0})
    banco.gravar(conexao, 1000.0, {"cpu_uso": 2.0})
    linhas = banco.ler_intervalo(conexao, 0, 2000)
    assert len(linhas) == 1
    assert linhas[0]["cpu_uso"] == pytest.approx(2.0)


def test_reabrir_com_campo_novo_migra_a_tabela_existente(tmp_path, monkeypatch):
    # Simula o cenario real do item 3: um banco criado com um conjunto
    # reduzido de campos (a versao antiga de campos.CAMPOS), reaberto depois
    # com o conjunto completo -- sem apagar nem recriar o arquivo.
    caminho = tmp_path / "migra.db"

    campos_reduzidos = (("cpu_uso", 10), ("cpu_temp", 10))
    monkeypatch.setattr(campos, "CAMPOS", campos_reduzidos)
    monkeypatch.setattr(campos, "NOMES", tuple(n for n, _ in campos_reduzidos))
    monkeypatch.setattr(campos, "FATORES", dict(campos_reduzidos))

    conexao = banco.abrir(caminho)
    banco.gravar(conexao, 1000.0, {"cpu_uso": 40.0, "cpu_temp": 60.0})
    conexao.close()

    colunas_antes = {
        linha[1]
        for linha in sqlite3.connect(caminho).execute(
            "PRAGMA table_info(amostras_5s)"
        )
    }
    assert "gpu_uso" not in colunas_antes

    monkeypatch.undo()  # volta campos.CAMPOS ao conjunto completo real

    conexao = banco.abrir(caminho)
    try:
        colunas_depois = {
            linha[1] for linha in conexao.execute("PRAGMA table_info(amostras_5s)")
        }
        for nome in campos.NOMES:
            assert nome in colunas_depois

        # a linha antiga continua legivel, com os campos novos vazios (None),
        # nunca zero -- e a gravacao nomeando colunas continua funcionando.
        linha = banco.ler_intervalo(conexao, 0, 2000)[0]
        assert linha["cpu_uso"] == pytest.approx(40.0)
        assert linha["gpu_uso"] is None

        banco.gravar(conexao, 2000.0, {"cpu_uso": 1.0, "gpu_uso": 99.0})
        linha_nova = banco.ler_intervalo(conexao, 0, 3000)[1]
        assert linha_nova["gpu_uso"] == pytest.approx(99.0)
    finally:
        conexao.close()


def test_ultima_amostra_tabela_vazia_devolve_none(conexao):
    assert banco.ultima_amostra(conexao) is None


def test_ultima_amostra_devolve_os_campos_certos(conexao):
    banco.gravar(conexao, 1000.0, {"cpu_temp": 62.4, "gpu_uso": 88.0})
    amostra = banco.ultima_amostra(conexao)
    assert amostra["timestamp"] == pytest.approx(1000.0)
    assert amostra["cpu_temp"] == pytest.approx(62.4)
    assert amostra["gpu_uso"] == pytest.approx(88.0)
    assert amostra["cpu_uso"] is None  # campo nao gravado, ausencia


def test_ultima_amostra_pega_a_mais_recente_nao_a_primeira(conexao):
    banco.gravar(conexao, 1000.0, {"cpu_uso": 10.0})
    banco.gravar(conexao, 2000.0, {"cpu_uso": 20.0})
    banco.gravar(conexao, 1500.0, {"cpu_uso": 15.0})  # gravada por ultimo, mas timestamp do meio
    amostra = banco.ultima_amostra(conexao)
    assert amostra["timestamp"] == pytest.approx(2000.0)
    assert amostra["cpu_uso"] == pytest.approx(20.0)


# --- abrir_leitura (F1/F3): o overlay precisa de um leitor de verdade, sem
# CREATE/ALTER/PRAGMA de escrita -- ver o comentario da funcao em banco.py.


def test_abrir_leitura_le_o_que_a_conexao_de_escrita_gravou(tmp_path):
    caminho = tmp_path / "leitura.db"
    escrita = banco.abrir(caminho)
    banco.gravar(escrita, 1000.0, {"cpu_uso": 42.0})
    escrita.close()

    leitura = banco.abrir_leitura(caminho)
    try:
        amostra = banco.ultima_amostra(leitura)
        assert amostra["cpu_uso"] == pytest.approx(42.0)
    finally:
        leitura.close()


def test_abrir_leitura_em_banco_inexistente_nao_cria_o_arquivo(tmp_path):
    caminho = tmp_path / "nunca-existiu.db"
    with pytest.raises(Exception):
        banco.abrir_leitura(caminho)
    assert not caminho.exists()


# --- _migrar_colunas_novas tolera "duplicate column" de um escritor
# concorrente (F1/F3), mas nao qualquer outro OperationalError.


class _ConexaoFalsaMigracao:
    """Duble minimo: so' precisa responder a PRAGMA table_info (dizendo que a
    coluna falta) e a ALTER TABLE (levantando o erro que o teste quer). Nao
    tenta reproduzir uma corrida real de dois processos/conexoes -- isso e'
    flaky e desnecessario; o ponto e' so' a tolerancia da mensagem especifica.
    """

    def __init__(self, erro_no_alter):
        self._erro_no_alter = erro_no_alter
        self.commits = 0

    def execute(self, sql, *args):
        if sql.startswith("PRAGMA table_info"):
            # Nenhuma coluna existente -- tudo em `campos.NOMES`/`agregacao.COLUNAS`
            # aparece como faltando, forcando o ALTER TABLE a ser tentado.
            return []
        if sql.startswith("ALTER TABLE"):
            raise self._erro_no_alter
        raise AssertionError(f"SQL inesperado no duble: {sql}")

    def commit(self):
        self.commits += 1


def test_migrar_colunas_tolera_duplicate_column_de_escritor_concorrente():
    # FALSIFICAR: tirar o try/except do ALTER TABLE em _migrar_colunas_novas
    # deixa este teste vermelho (a excecao sobe).
    conexao = _ConexaoFalsaMigracao(
        sqlite3.OperationalError("duplicate column name: cpu_uso")
    )
    banco._migrar_colunas_novas(conexao)  # nao pode levantar


def test_migrar_colunas_propaga_operationalerror_que_nao_e_duplicate_column():
    conexao = _ConexaoFalsaMigracao(sqlite3.OperationalError("database is locked"))
    with pytest.raises(sqlite3.OperationalError):
        banco._migrar_colunas_novas(conexao)


def test_ler_lote_semiaberto_inclui_o_ultimo_segundo_e_exclui_o_limite(conexao):
    # `timestamp` e' REAL (regra 10): uma amostra em `limite - 0,4` existe e
    # pertence ao ultimo minuto do lote. Ler com `<= limite - 1` a perdia
    # (auditoria 1-coletor-banco, I1: 174 minutos gravados sem ela).
    limite = 1_000_000_080.0
    banco.gravar(conexao, 1_000_000_020.0, {"cpu_uso": 1.0})
    banco.gravar(conexao, limite - 0.4, {"cpu_uso": 2.0})
    banco.gravar(conexao, limite, {"cpu_uso": 3.0})
    linhas = banco.ler_intervalo_semiaberto(conexao, 1_000_000_020.0, limite)
    assert [linha["timestamp"] for linha in linhas] == [
        pytest.approx(1_000_000_020.0), pytest.approx(limite - 0.4),
    ]
    assert linhas[1]["cpu_uso"] == pytest.approx(2.0)
