import pytest

from mypc_monitor import agregacao, banco, campos


@pytest.fixture
def conexao(tmp_path):
    conexao = banco.abrir(tmp_path / "teste.db")
    yield conexao
    conexao.close()


def test_grava_e_le_o_resumo(conexao):
    banco.gravar_minuto(conexao, 1_000_000_020, {"cpu_uso_media": 30.0,
                                                 "cpu_uso_pico": 60.0})
    linhas = banco.ler_minutos(conexao, 0, 2_000_000_000)
    assert len(linhas) == 1
    assert linhas[0]["minuto"] == 1_000_000_020
    assert linhas[0]["cpu_uso_media"] == pytest.approx(30.0)
    assert linhas[0]["cpu_uso_pico"] == pytest.approx(60.0)


def test_coluna_ausente_fica_nula(conexao):
    banco.gravar_minuto(conexao, 60, {"cpu_uso_media": 1.0})
    assert banco.ler_minutos(conexao, 0, 120)[0]["cpu_temp_media"] is None


def test_resumo_e_gravado_como_inteiro(conexao):
    banco.gravar_minuto(conexao, 60, {"cpu_temp_media": 62.4})
    cru = conexao.execute("SELECT cpu_temp_media FROM amostras_1min").fetchone()[0]
    assert cru == 624
    assert isinstance(cru, int)


def test_regravar_o_mesmo_minuto_nao_duplica(conexao):
    banco.gravar_minuto(conexao, 60, {"cpu_uso_media": 1.0})
    banco.gravar_minuto(conexao, 60, {"cpu_uso_media": 2.0})
    linhas = banco.ler_minutos(conexao, 0, 120)
    assert len(linhas) == 1
    assert linhas[0]["cpu_uso_media"] == pytest.approx(2.0)


def test_ler_minutos_ordena_e_respeita_limites(conexao):
    for minuto in (180, 60, 120):
        banco.gravar_minuto(conexao, minuto, {"cpu_uso_media": 1.0})
    assert [l["minuto"] for l in banco.ler_minutos(conexao, 90, 200)] == [120, 180]


def test_ultimo_minuto_resumido(conexao):
    assert banco.ultimo_minuto_resumido(conexao) is None
    banco.gravar_minuto(conexao, 60, {"cpu_uso_media": 1.0})
    banco.gravar_minuto(conexao, 180, {"cpu_uso_media": 1.0})
    assert banco.ultimo_minuto_resumido(conexao) == 180


def test_podar_nao_toca_na_tabela_de_minutos(conexao):
    # A tabela de 1 minuto e' permanente: e' ela que responde "como estava
    # marco". So o bruto de 5 s tem janela rolante.
    banco.gravar_minuto(conexao, 60, {"cpu_uso_media": 1.0})
    banco.podar(conexao, 1_000_000_000)
    assert len(banco.ler_minutos(conexao, 0, 120)) == 1


def test_tabela_de_minutos_tambem_migra_colunas_novas(tmp_path, monkeypatch):
    from mypc_monitor import campos

    caminho = tmp_path / "migra.db"
    reduzidos = campos.CAMPOS[:3]
    monkeypatch.setattr(campos, "CAMPOS", reduzidos)
    monkeypatch.setattr(campos, "NOMES", tuple(n for n, _ in reduzidos))
    monkeypatch.setattr(
        agregacao, "COLUNAS",
        tuple(s for n, _ in reduzidos for s in (f"{n}_media", f"{n}_pico")),
    )
    banco.abrir(caminho).close()

    monkeypatch.undo()
    conexao = banco.abrir(caminho)
    try:
        existentes = {
            linha[1] for linha in conexao.execute("PRAGMA table_info(amostras_1min)")
        }
        assert set(agregacao.COLUNAS) <= existentes
    finally:
        conexao.close()


def test_toda_coluna_de_1min_resolve_o_fator_do_seu_campo():
    # `_fator_da_coluna` corta no ULTIMO underscore para achar o campo, o que
    # so funciona enquanto os sufixos de `agregacao.COLUNAS` nao tiverem
    # underscore: um "_desvio_padrao" no futuro daria KeyError na PRIMEIRA
    # gravacao, dentro do coletor sem console. A conta e' refeita aqui pelo
    # caminho oposto -- do campo para a coluna -- e a contagem garante que
    # nenhuma coluna ficou de fora.
    assert agregacao.COLUNAS  # senao o laco abaixo seria verdade vacua
    for coluna in agregacao.COLUNAS:
        # O campo achado por PREFIXO, nao por `rsplit` -- que e' justamente o
        # que a funcao faz e o que se quer conferir.
        donos = [nome for nome in campos.NOMES if coluna.startswith(nome + "_")]
        assert len(donos) == 1, coluna
        assert banco._fator_da_coluna(coluna) == campos.FATORES[donos[0]]


def test_ler_minutos_picos_e_a_projecao_de_ler_minutos(conexao):
    # Task 8 das correcoes da auditoria (3-gui I4): o Historico lia e
    # desescalava as 36 colunas para desenhar 4. A leitura nova tem de dar
    # EXATAMENTE os mesmos valores dessas 4 -- inclusive None e zero.
    picos = ("cpu_uso_pico", "cpu_temp_pico", "gpu_uso_pico", "gpu_temp_pico")
    banco.gravar_minuto(conexao, 60, {"cpu_uso_pico": 12.3, "cpu_temp_pico": 61.7,
                                      "gpu_uso_pico": 0.0, "gpu_temp_pico": 45.1,
                                      "cpu_uso_media": 5.0})
    banco.gravar_minuto(conexao, 120, {"cpu_uso_pico": 100.0})
    banco.gravar_minuto(conexao, 180, {"gpu_temp_pico": 80.0})
    banco.gravar_minuto(conexao, 240, {"cpu_uso_pico": 1.0})
    completos = banco.ler_minutos(conexao, 60, 180)
    so_picos = banco.ler_minutos_picos(conexao, 60, 180)
    assert len(so_picos) == 3  # contagem: 240 fica fora, 60 e 180 dentro
    assert so_picos == [
        {"minuto": linha["minuto"], **{coluna: linha[coluna] for coluna in picos}}
        for linha in completos
    ]
    assert so_picos[0]["gpu_uso_pico"] == 0.0  # zero e' zero
    assert so_picos[1]["cpu_temp_pico"] is None  # ausencia e' None
