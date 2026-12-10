import os

import pytest

from mypc_monitor import banco
from mypc_monitor.armazenamento import foto, historico, varredura
from mypc_monitor.gui.modelo_armazenamento import ModeloArmazenamento

MB = 1024 * 1024
GB = 1024 ** 3
AGORA = 2_000_000_000.0


def escrever(caminho, tamanho):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, "wb") as f:
        f.truncate(tamanho)


@pytest.fixture
def ambiente(tmp_path):
    disco = tmp_path / "T"
    escrever(disco / "Renders" / "v.mp4", 5 * MB)
    escrever(disco / "Renders" / "p.txt", 10)
    escrever(disco / "Fotos" / "a.jpg", 2 * MB)
    fotos = tmp_path / "fotos"
    r = varredura.varrer(str(disco))
    foto.gravar(r, foto.caminho_foto("T:", fotos), "T:")
    con = banco.abrir(tmp_path / "m.db")
    regras_json = tmp_path / "regras.json"
    regras_json.write_text('{"limites_livre_gb": {"T:": 15}, "regras": []}', encoding="utf-8")
    m = ModeloArmazenamento(con, diretorio_fotos=fotos, caminho_regras=regras_json,
                            relogio=lambda: AGORA, discos={"T:": str(disco), "Y:": "Y:\\"},
                            livre=lambda raiz: None if raiz == "Y:\\" else 10 * GB,
                            ler_programas=lambda: [{"nome": "App", "bytes": 3 * GB}])
    yield {"m": m, "con": con, "disco": disco, "r": r}
    m.fechar()
    con.close()


def test_discos_marca_limite_e_desconectado(ambiente):
    por = {d["disco"]: d for d in ambiente["m"].discos()}
    assert por["T:"]["abaixo_limite"] is True
    assert por["T:"]["foto_em"] is not None
    assert por["Y:"]["conectado"] is False
    assert por["Y:"]["livre"] is None
    assert por["Y:"]["foto_em"] is None


def test_resumo_categorias_e_crescimento_sem_historico_e_none(ambiente):
    res = ambiente["m"].resumo("T:")
    cats = {chave: b for chave, _rot, b in res["categorias"]}
    assert cats["videos"] == 5 * MB
    assert res["crescimento"][1]["total"] is None
    assert ambiente["m"].resumo("Y:") is None


def test_crescimento_com_historico(ambiente):
    con = ambiente["con"]
    hoje = historico.dia_de(AGORA)
    ontem = historico.dia_de(AGORA - 86400)
    base = {"total": 100, "livre": 0, "arquivos": 1, "pulados_reparse": 0,
            "sem_permissao": 0, "duracao_s": 1}
    historico.gravar_dia(con, ontem, "T:", dict(base, usado=50, categorias={"videos": 40},
                                                pastas={"T\\Renders": 40}))
    historico.gravar_dia(con, hoje, "T:", dict(base, usado=80, categorias={"videos": 70},
                                               pastas={"T\\Renders": 70, "T\\Nova": 200}))
    res = ambiente["m"].resumo("T:")
    assert res["crescimento"][1]["total"] == 30
    assert res["crescimento"][1]["categorias"]["videos"] == 30
    assert res["crescimento"][7]["total"] is None
    assert res["cresceram"][0] == ("T\\Renders", 30)


def test_pastas_com_linha_de_pequenos_e_fracao(ambiente):
    m = ambiente["m"]
    raiz = m.pastas("T:")
    nomes = [l["nome"] for l in raiz["linhas"]]
    assert nomes == ["Renders", "Fotos"]
    renders = raiz["linhas"][0]
    dentro = m.pastas("T:", renders["id"])
    tipos = [l["tipo"] for l in dentro["linhas"]]
    assert tipos == ["arquivo", "pequenos"]
    assert dentro["trilha"][-1][1] == "Renders"
    assert 0 < renders["fracao"] <= 1


def test_grandes_e_duplicatas_e_programas(ambiente):
    m = ambiente["m"]
    assert [a["bytes"] for a in m.grandes("T:")] == [5 * MB, 2 * MB]
    assert len(m.arquivos_para_duplicatas()) == 2
    assert m.programas() == [{"nome": "App", "bytes": 3 * GB}]


def test_varrer_agora_cria_pedido(ambiente):
    pid = ambiente["m"].varrer_agora()
    assert historico.ultimo_pedido(ambiente["con"])["id"] == pid
    assert historico.ultimo_pedido(ambiente["con"])["origem"] == "botao"


def test_modelo_nao_segura_a_foto_aberta(ambiente, tmp_path):
    """No Windows, os.replace falha sobre arquivo com handle aberto. A aba
    fica aberta por dias; se o modelo segurasse a foto, toda varredura
    seguinte daquele disco falharia."""
    m = ambiente["m"]
    m.resumo("T:")
    m.pastas("T:")
    m.grandes("T:")
    m.limpeza()
    m.discos()
    destino = foto.caminho_foto("T:", tmp_path / "fotos")
    foto.gravar(ambiente["r"], destino, "T:")


def _modelo_com_regras(ambiente, tmp_path, caminho):
    return ModeloArmazenamento(ambiente["con"], diretorio_fotos=tmp_path / "fotos",
                               caminho_regras=caminho, relogio=lambda: AGORA,
                               discos={"T:": str(ambiente["disco"])},
                               livre=lambda raiz: 10 * GB, ler_programas=lambda: [])


@pytest.mark.parametrize("quebrar", ["nao_objeto", "nao_criavel"])
def test_regras_quebradas_nao_derrubam_discos_nem_limpeza(ambiente, tmp_path, quebrar):
    if quebrar == "nao_objeto":
        caminho = tmp_path / "lista.json"
        caminho.write_text("[]", encoding="utf-8")
    else:
        arquivo = tmp_path / "arquivo.txt"
        arquivo.write_text("x", encoding="utf-8")
        caminho = arquivo / "regras.json"
    m = _modelo_com_regras(ambiente, tmp_path, caminho)
    linhas = m.discos()
    assert [d["disco"] for d in linhas] == ["T:"]
    assert linhas[0]["abaixo_limite"] is False
    resultado = m.limpeza()
    assert resultado["erro"]
    assert resultado["grupos"] == []


def test_caminho_da_pasta_sem_foto_devolve_none(ambiente):
    assert ambiente["m"].caminho_da_pasta("Y:", 0) is None


def _modelo_com_arvore_funda(tmp_path):
    disco = tmp_path / "F"
    escrever(disco / "a" / "b" / "c" / "d" / "fundo.bin", 3 * MB)
    escrever(disco / "a" / "b" / "irmao.bin", 4 * MB)
    escrever(disco / "a" / "x" / "outro.bin", 2 * MB)
    escrever(disco / "z" / "pequeno.txt", 10)
    escrever(disco / "raiz.bin", 6 * MB)
    fotos = tmp_path / "fotos"
    foto.gravar(varredura.varrer(str(disco)), foto.caminho_foto("F:", fotos), "F:")
    con = banco.abrir(tmp_path / "m.db")
    m = ModeloArmazenamento(con, diretorio_fotos=fotos, relogio=lambda: AGORA,
                            discos={"F:": str(disco)}, livre=lambda raiz: 10 * GB,
                            ler_programas=lambda: [])
    return m, con, foto.caminho_foto("F:", fotos)


def test_caminho_da_pasta_e_grandes_sobem_a_trilha_sem_montar_todos_os_caminhos(
    tmp_path, monkeypatch
):
    # Task 8 das correcoes da auditoria (3-gui M5): `caminho_da_pasta`
    # montava os 250 mil caminhos do C: para devolver UM (~0,3-0,4 s por
    # duplo clique), e `grandes` fazia o mesmo para 200 arquivos. O
    # resultado tem de ser o MESMO de `foto.caminhos`, para TODA pasta.
    m, con, destino = _modelo_com_arvore_funda(tmp_path)
    try:
        foto_con = foto.abrir(destino)
        referencia = foto.caminhos(foto_con)
        grandes_ref = {c: foto.maiores(foto_con, 200, c) for c in (None, "outros")}
        foto_con.close()
        assert len(referencia) >= 7  # raiz, a, a\b, a\b\c, a\b\c\d, a\x, z

        def proibido(*args, **kwargs):
            raise AssertionError("foto.caminhos montou todos os caminhos")

        monkeypatch.setattr(foto, "caminhos", proibido)
        assert [m.caminho_da_pasta("F:", i) for i in range(len(referencia))] == referencia
        assert m.caminho_da_pasta("F:", len(referencia)) is None
        assert m.caminho_da_pasta("F:", -1) is None
        assert m.grandes("F:") == grandes_ref[None]
        assert len(m.grandes("F:")) == 4
        assert m.grandes("F:", "outros") == grandes_ref["outros"]
    finally:
        con.close()


def test_pastas_com_id_inexistente_devolve_none(ambiente):
    assert ambiente["m"].pastas("T:", 99999) is None


def test_limpeza_fecha_fotos_ja_abertas_se_uma_abertura_falha(ambiente, tmp_path, monkeypatch):
    outra = foto.caminho_foto("U:", tmp_path / "fotos")
    foto.gravar(ambiente["r"], outra, "U:")
    abertas = []
    original = foto.abrir

    def abrir_falhando(destino):
        if len(abertas) == 1:
            raise OSError("falha simulada")
        con = original(destino)
        abertas.append(con)
        return con

    monkeypatch.setattr(foto, "abrir", abrir_falhando)
    with pytest.raises(OSError):
        ambiente["m"].limpeza()
    monkeypatch.setattr(foto, "abrir", original)
    with pytest.raises(Exception):
        abertas[0].execute("SELECT 1")  # conexao fechada
    foto.gravar(ambiente["r"], foto.caminho_foto("T:", tmp_path / "fotos"), "T:")
    foto.gravar(ambiente["r"], outra, "U:")


def test_limpeza_com_regras_invalidas_devolve_erro(ambiente, tmp_path):
    ruim = tmp_path / "ruim.json"
    ruim.write_text("{", encoding="utf-8")
    m = ModeloArmazenamento(ambiente["con"], diretorio_fotos=tmp_path, caminho_regras=ruim,
                            discos={}, livre=lambda r: None, ler_programas=lambda: [])
    resultado = m.limpeza()
    assert "linha 1" in resultado["erro"]
    assert resultado["grupos"] == []
    m.fechar()


def test_ultimo_pedido_do_modelo_nao_esconde_erro_atras_de_ignorado(ambiente):
    con = ambiente["con"]
    erro = historico.pedir(con, AGORA, "botao")
    historico.marcar(con, erro, "com_erro", AGORA + 1, erro="boom")
    ign = historico.pedir(con, AGORA + 2, "botao")
    historico.marcar(con, ign, "ignorado", AGORA + 3)
    assert ambiente["m"].ultimo_pedido()["estado"] == "com_erro"


# ---- auditoria 4: hardlinks, nuvem, sumiu, varredura morta, foto antiga ----

def test_resumo_traz_hardlinks_nuvem_e_sumidos_da_foto(tmp_path):
    disco = tmp_path / "H"
    escrever(disco / "a" / "f.mp4", 3 * MB)
    os.link(disco / "a" / "f.mp4", disco / "upload-f.mp4")
    fotos = tmp_path / "fotos"
    foto.gravar(varredura.varrer(str(disco)), foto.caminho_foto("H:", fotos), "H:")
    con = banco.abrir(tmp_path / "m.db")
    try:
        m = ModeloArmazenamento(con, diretorio_fotos=fotos, caminho_regras=tmp_path / "r.json",
                                relogio=lambda: AGORA, discos={"H:": str(disco)},
                                livre=lambda r: 10 * GB, ler_programas=lambda: [])
        res = m.resumo("H:")
        assert res["hardlink_bytes"] == 3 * MB
        assert res["nuvem_bytes"] == 0
        assert res["sumiram"] == 0
        assert {a["nlink"] for a in m.grandes("H:")} == {2}
    finally:
        con.close()


def _foto_antiga(destino):
    import sqlite3
    destino.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(destino)
    con.execute("CREATE TABLE pastas (id INTEGER PRIMARY KEY, pai INTEGER, nome TEXT NOT NULL, "
                "bytes INTEGER, arquivos INTEGER, pastas_filhas INTEGER, pequenos_n INTEGER, "
                "pequenos_bytes INTEGER, pequenos_modificado REAL, modificado_max REAL)")
    con.execute("CREATE TABLE arquivos (pasta INTEGER, nome TEXT, bytes INTEGER, modificado REAL, categoria TEXT)")
    con.execute("CREATE TABLE categorias (categoria TEXT PRIMARY KEY, bytes INTEGER, arquivos INTEGER)")
    con.execute("CREATE TABLE meta (chave TEXT PRIMARY KEY, valor)")
    con.execute("INSERT INTO pastas VALUES (0, NULL, 'V:', 5242880, 1, 0, 0, 0, NULL, 1000)")
    con.execute("INSERT INTO arquivos VALUES (0, 'velho.mp4', 5242880, 1000, 'videos')")
    con.execute("INSERT INTO categorias VALUES ('videos', 5242880, 1)")
    con.executemany("INSERT INTO meta VALUES (?,?)", (("disco", "V:"), ("fim", 1000.0),
                                                     ("sem_permissao", 0), ("pulados_reparse", 0)))
    con.commit()
    con.close()


def test_foto_antiga_sem_colunas_novas_nao_quebra_o_modelo(tmp_path):
    fotos = tmp_path / "fotos"
    _foto_antiga(foto.caminho_foto("V:", fotos))
    con = banco.abrir(tmp_path / "m.db")
    try:
        m = ModeloArmazenamento(con, diretorio_fotos=fotos, caminho_regras=tmp_path / "r.json",
                                relogio=lambda: AGORA, discos={}, livre=lambda r: None,
                                ler_programas=lambda: [])
        res = m.resumo("V:")
        assert res["hardlink_bytes"] is None and res["nuvem_bytes"] is None and res["sumiram"] is None
        assert m.grandes("V:")[0]["nlink"] is None
        assert m.pastas("V:", 0)["linhas"][0]["nlink"] is None
        assert m.arquivos_para_duplicatas()[0]["nuvem"] is None
        assert m.limpeza()["erro"] is None
    finally:
        con.close()


def test_limpeza_marca_o_item_que_sumiu_do_disco(ambiente, tmp_path):
    disco = ambiente["disco"]
    escrever(disco / "Renders" / "upload-x.mp4", 4 * MB)
    escrever(disco / "Renders" / "upload-y.mp4", 2 * MB)
    for nome in ("upload-x.mp4", "upload-y.mp4"):
        os.utime(disco / "Renders" / nome, (AGORA - 30 * 86400,) * 2)
    # A regra acha a foto pela letra REAL do caminho (a pasta temporaria mora no C:).
    letra = str(disco)[:2].upper()
    fotos = tmp_path / "fotos-limpeza"
    foto.gravar(varredura.varrer(str(disco)), foto.caminho_foto(letra, fotos), letra)
    # Arquivo do proprio teste (arvore sintetica), removido para simular a foto velha.
    (disco / "Renders" / "upload-x.mp4").unlink()
    regras_json = tmp_path / "regras-up.json"
    regras_json.write_text(
        '{"regras": [{"id": "up", "tipo": "arquivos", "nomes": ["upload-*.mp4"], '
        '"pastas": ["' + str(disco).replace(chr(92), chr(92) * 2) + '"], "idade_min_dias": 7, '
        '"acao": "apagar", "motivo": "m"}]}', encoding="utf-8")
    m = ModeloArmazenamento(ambiente["con"], diretorio_fotos=fotos, caminho_regras=regras_json,
                            relogio=lambda: AGORA, discos={letra: str(disco)},
                            livre=lambda r: 10 * GB, ler_programas=lambda: [])
    [grupo] = m.limpeza()["grupos"]
    assert grupo["erro"] is None, grupo["erro"]
    por_nome = {os.path.basename(i["caminho"]): i for i in grupo["itens"]}
    assert por_nome["upload-x.mp4"]["observacao"] == "sumiu do disco desde a foto"
    assert grupo["total"] == 2 * MB


def test_varrendo_com_pedido_de_antes_do_boot_libera_o_botao(ambiente, tmp_path):
    con = ambiente["con"]
    pid = historico.pedir(con, AGORA - 3000, "diaria")
    historico.marcar(con, pid, "rodando", AGORA - 3000)
    historico.gravar_progresso(con, "T:", "rodando", 1234, AGORA - 2990)
    m = ModeloArmazenamento(con, diretorio_fotos=tmp_path / "fotos", caminho_regras=tmp_path / "r.json",
                            relogio=lambda: AGORA, discos={}, livre=lambda r: None,
                            ler_programas=lambda: [], boot_em=lambda: AGORA - 600)
    assert m.varrendo() is False
    assert historico.ler_progresso(con)["T:"]["estado"] == "erro"


def test_limpeza_com_disco_desconectado_nao_diz_que_tudo_sumiu(ambiente, tmp_path):
    disco = ambiente["disco"]
    escrever(disco / "Renders" / "upload-z.mp4", 4 * MB)
    os.utime(disco / "Renders" / "upload-z.mp4", (AGORA - 30 * 86400,) * 2)
    letra = str(disco)[:2].upper()
    fotos = tmp_path / "fotos-desconectado"
    foto.gravar(varredura.varrer(str(disco)), foto.caminho_foto(letra, fotos), letra)
    regras_json = tmp_path / "regras-z.json"
    regras_json.write_text(
        '{"regras": [{"id": "up", "tipo": "arquivos", "nomes": ["upload-*.mp4"], '
        '"pastas": ["' + str(disco).replace(chr(92), chr(92) * 2) + '"], "idade_min_dias": 7, '
        '"acao": "apagar", "motivo": "m"}]}', encoding="utf-8")
    # Finge o disco fora: a raiz e tudo nele "nao existem".
    m = ModeloArmazenamento(ambiente["con"], diretorio_fotos=fotos, caminho_regras=regras_json,
                            relogio=lambda: AGORA, discos={}, livre=lambda r: None,
                            ler_programas=lambda: [],
                            existe=lambda c: not str(c).upper().startswith(letra))
    [grupo] = m.limpeza()["grupos"]
    assert grupo["erro"] is None
    [item] = grupo["itens"]
    assert item["observacao"] == "disco desconectado (não conferido)"
    assert grupo["total"] == 4 * MB


def test_tipos_por_disco_e_total(ambiente):
    dados = ambiente["m"].tipos()
    assert dados["discos"]["T:"]["videos"] == (5 * MB, 1)
    assert dados["discos"]["T:"]["imagens"] == (2 * MB, 1)
    assert dados["total"]["documentos"] == (10, 1)


def test_extensoes_de_uma_categoria_com_descricao(ambiente):
    linhas = ambiente["m"].extensoes("T:", categoria="documentos")
    assert linhas[0]["extensao"] == ".txt"
    assert linhas[0]["descricao"] == "documentos"
    assert linhas[0]["rotulo"] == ".txt"


def test_extensoes_de_um_tipo_em_todos_os_discos(ambiente):
    linhas = ambiente["m"].extensoes(None, tipo="videos")
    assert [(l["extensao"], l["bytes"]) for l in linhas] == [(".mp4", 5 * MB)]


def test_grandes_por_extensao(ambiente):
    arquivos = ambiente["m"].grandes("T:", "videos", extensao=".mp4")
    assert [a["caminho"].rsplit("\\", 1)[1] for a in arquivos] == ["v.mp4"]
