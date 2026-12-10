"""O que tem dentro de cada categoria/tipo: espaco por extensao, com uma
descricao curta, e o caminho dali para os arquivos (Arquivos grandes)."""

import sqlite3

from mypc_monitor.armazenamento import extensoes, foto, varredura

MB = 1024 * 1024


def escrever(caminho, tamanho):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, "wb") as f:
        f.truncate(tamanho)


def _foto(tmp_path):
    raiz = tmp_path / "raiz"
    escrever(raiz / "jogo" / "dados.PAK", 5 * MB)
    escrever(raiz / "jogo" / "outro.pak", 2 * MB)
    escrever(raiz / "jogo" / "LEIAME", 10)
    escrever(raiz / "x" / "lib.dll", 3 * MB)
    escrever(raiz / "x" / "video.mp4", 4 * MB)
    destino = tmp_path / "foto-Q.db"
    foto.gravar(varredura.varrer(str(raiz)), destino, "Q:")
    return foto.abrir(destino)


def test_varredura_soma_por_categoria_e_extensao_inclusive_pequenos(tmp_path):
    escrever(tmp_path / "a.PAK", 2 * MB)
    escrever(tmp_path / "b.pak", 100)
    escrever(tmp_path / "SEM", 7)
    r = varredura.varrer(str(tmp_path))
    assert r.extensoes[("outros", ".pak")] == [2 * MB + 100, 2]
    assert r.extensoes[("outros", "")] == [7, 1]


def test_foto_le_extensoes_de_uma_categoria_do_maior_para_o_menor(tmp_path):
    con = _foto(tmp_path)
    try:
        linhas = foto.ler_extensoes(con, categoria="outros")
    finally:
        con.close()
    assert [(l["extensao"], l["bytes"], l["arquivos"]) for l in linhas] == [
        (".pak", 7 * MB, 2), ("", 10, 1)]


def test_foto_le_extensoes_por_filtro_de_extensao(tmp_path):
    con = _foto(tmp_path)
    try:
        linhas = foto.ler_extensoes(con, aceitar=lambda ext: ext in (".mp4", ".dll"))
    finally:
        con.close()
    assert [l["extensao"] for l in linhas] == [".mp4", ".dll"]


def test_foto_antiga_sem_extensoes_devolve_none(tmp_path):
    destino = tmp_path / "foto-Q.db"
    sqlite3.connect(destino).close()
    con = foto.abrir(destino)
    try:
        assert foto.ler_extensoes(con, categoria="outros") is None
    finally:
        con.close()


def test_maiores_filtra_por_extensao_sem_caixa_e_sem_extensao(tmp_path):
    con = _foto(tmp_path)
    try:
        pak = foto.maiores(con, 10, "outros", extensao=".pak")
        assert sorted(a["caminho"].rsplit("\\", 1)[1] for a in pak) == ["dados.PAK", "outro.pak"]
        # LEIAME tem 10 bytes: nao esta entre os arquivos >= 1 MiB.
        assert foto.maiores(con, 10, "outros", extensao="") == []
    finally:
        con.close()


def test_descricao_de_extensoes_comuns_e_desconhecida():
    assert "biblioteca" in extensoes.descrever(".dll").lower()
    assert "jogo" in extensoes.descrever(".PAK").lower()
    assert extensoes.descrever("") == "sem extensão"
    assert extensoes.descrever(".xyz123") == ""
    assert "iso" in extensoes.descrever(".iso").lower()


def test_rotulo_da_extensao():
    assert extensoes.rotulo(".pak") == ".pak"
    assert extensoes.rotulo("") == "(sem extensão)"


def test_dll_e_vhdx_fora_de_program_files_tem_categoria_certa():
    from mypc_monitor.armazenamento import categorias
    assert categorias.classificar("C:\\Users\\u\\AppData\\Local\\x\\chrome.dll") == "programas"
    assert categorias.classificar("C:\\Users\\u\\AppData\\Local\\Docker\\docker_data.vhdx") == "imagens_de_disco"
    assert categorias.classificar("D:\\isos\\win.iso") == "imagens_de_disco"
    assert categorias.classificar("C:\\Windows\\System32\\x.dll") == "sistema"


def test_dll_tem_tipo_proprio_em_por_tipo():
    from mypc_monitor.armazenamento import tipos
    assert tipos.classificar("chrome.dll") == "programas"
    assert tipos.classificar("x.vhdx") == "imagens_de_disco"


def test_categoria_e_tipo_usam_o_mesmo_mapa():
    from mypc_monitor.armazenamento import categorias, tipos
    for ext, tipo in tipos._POR_EXTENSAO.items():
        esperado = categorias.CATEGORIA_DO_TIPO[tipo]
        assert categorias.classificar("D:\\x\\a" + ext) == esperado, ext


def test_jsonl_tem_descricao():
    assert extensoes.descrever(".jsonl") != ""
    assert extensoes.descrever(".ndjson") != ""
