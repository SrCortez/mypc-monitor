import os

import pytest

from mypc_monitor.armazenamento import foto, varredura

MB = 1024 * 1024


def escrever(caminho, tamanho):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, "wb") as f:
        f.truncate(tamanho)


@pytest.fixture
def resultado(tmp_path):
    raiz = tmp_path / "disco"
    escrever(raiz / "Renders" / "video-45" / "video-45.mp4", 5 * MB)
    escrever(raiz / "Renders" / "video-45" / "log.txt", 10)
    escrever(raiz / "Renders" / "cn-09" / "cn-09.mp4", 3 * MB)
    escrever(raiz / "Downloads" / "musica.wav", 2 * MB)
    return varredura.varrer(str(raiz))


def test_caminho_da_foto(tmp_path):
    assert foto.caminho_foto("C:", tmp_path) == tmp_path / "foto-C.db"


def test_grava_e_le_de_volta(tmp_path, resultado):
    destino = foto.caminho_foto("T:", tmp_path)
    foto.gravar(resultado, destino, "T:")
    con = foto.abrir(destino)
    meta = foto.ler_meta(con)
    assert meta["disco"] == "T:"
    assert meta["total_arquivos"] == 4
    assert foto.ler_categorias(con)["videos"] == (8 * MB, 2)
    raiz = foto.pasta(con, 0)
    assert raiz["bytes"] == 10 * MB + 10
    nomes = [p["nome"] for p in foto.filhas(con, 0)]
    assert nomes == ["Renders", "Downloads"]


def test_caminhos_e_id_por_caminho(tmp_path, resultado):
    destino = tmp_path / "f.db"
    foto.gravar(resultado, destino, "T:")
    con = foto.abrir(destino)
    caminhos = foto.caminhos(con)
    raiz = resultado.pastas[0]["nome"]
    assert caminhos[0] == raiz + "\\"
    id_renders = foto.id_da_pasta(con, raiz + "\\RENDERS")
    assert caminhos[id_renders] == raiz + "\\Renders"
    assert foto.id_da_pasta(con, raiz + "\\nao-existe") is None


def test_maiores_e_filtro(tmp_path, resultado):
    destino = tmp_path / "f.db"
    foto.gravar(resultado, destino, "T:")
    con = foto.abrir(destino)
    todos = foto.maiores(con, n=10)
    assert [a["bytes"] for a in todos] == [5 * MB, 3 * MB, 2 * MB]
    assert todos[0]["caminho"].endswith("\\Renders\\video-45\\video-45.mp4")
    audio = foto.maiores(con, n=10, categoria="audio")
    assert [a["caminho"].rsplit("\\", 1)[1] for a in audio] == ["musica.wav"]


def test_pastas_acima_do_limiar(tmp_path, resultado):
    destino = tmp_path / "f.db"
    foto.gravar(resultado, destino, "T:")
    con = foto.abrir(destino)
    acima = foto.pastas_acima(con, 4 * MB)
    raiz = resultado.pastas[0]["nome"]
    assert set(acima) == {raiz + "\\", raiz + "\\Renders", raiz + "\\Renders\\video-45"}


def test_foto_ausente_e_none(tmp_path):
    assert foto.abrir(tmp_path / "nao-existe.db") is None


def test_troca_tenta_de_novo_quando_a_foto_esta_em_uso(tmp_path, monkeypatch):
    origem = tmp_path / "a.tmp"
    destino = tmp_path / "a.db"
    origem.write_bytes(b"novo")
    falhas = [PermissionError("em uso"), PermissionError("em uso")]
    real = os.replace

    def replace(a, b):
        if falhas:
            raise falhas.pop()
        real(a, b)

    monkeypatch.setattr(foto.os, "replace", replace)
    foto._trocar(origem, destino, dormir=lambda _s: None)
    assert destino.read_bytes() == b"novo"


def test_gravacao_que_falha_no_meio_deixa_a_foto_anterior_intacta(tmp_path, resultado, monkeypatch):
    destino = tmp_path / "f.db"
    foto.gravar(resultado, destino, "T:")
    antes = destino.read_bytes()

    def explode(*_a, **_k):
        raise RuntimeError("queda no meio")

    monkeypatch.setattr(foto, "_gravar_arquivos", explode)
    with pytest.raises(RuntimeError):
        foto.gravar(resultado, destino, "T:")
    assert destino.read_bytes() == antes
    assert not destino.with_suffix(".tmp").exists()


# ---- nlink e nuvem na foto (auditoria 4, I1-I3) ----

def test_grava_nlink_nuvem_e_os_totais_novos(tmp_path):
    raiz = tmp_path / "disco"
    escrever(raiz / "a" / "f.mp4", 2 * MB)
    os.link(raiz / "a" / "f.mp4", raiz / "upload-f.mp4")
    r = varredura.varrer(str(raiz))
    destino = tmp_path / "foto-T.db"
    foto.gravar(r, destino, "T:")
    con = foto.abrir(destino)
    try:
        meta = foto.ler_meta(con)
        assert meta["hardlink_bytes"] == 2 * MB
        assert meta["hardlink_arquivos"] == 1
        assert meta["nuvem_bytes"] == 0
        assert meta["nuvem_arquivos"] == 0
        assert meta["sumiram"] == 0
        linhas = foto.grandes(con)
        assert {l["nlink"] for l in linhas} == {2}
        assert {l["nuvem"] for l in linhas} == {0}
        assert {a["nlink"] for a in foto.arquivos_da_pasta(con, 0)} == {2}
        assert {a["nlink"] for a in foto.maiores(con)} == {2}
    finally:
        con.close()


def _foto_antiga(destino):
    """Foto gravada antes de 23/10/2026: sem as colunas nlink/nuvem e sem as
    chaves novas no meta. Fica no disco ate' a varredura diaria seguinte."""
    import sqlite3
    con = sqlite3.connect(destino)
    con.execute("CREATE TABLE pastas (id INTEGER PRIMARY KEY, pai INTEGER, nome TEXT NOT NULL, "
                "bytes INTEGER, arquivos INTEGER, pastas_filhas INTEGER, pequenos_n INTEGER, "
                "pequenos_bytes INTEGER, pequenos_modificado REAL, modificado_max REAL)")
    con.execute("CREATE TABLE arquivos (pasta INTEGER, nome TEXT, bytes INTEGER, modificado REAL, categoria TEXT)")
    con.execute("CREATE TABLE categorias (categoria TEXT PRIMARY KEY, bytes INTEGER, arquivos INTEGER)")
    con.execute("CREATE TABLE meta (chave TEXT PRIMARY KEY, valor)")
    con.execute("INSERT INTO pastas VALUES (0, NULL, 'T:', 5242880, 1, 0, 0, 0, NULL, 1000)")
    con.execute("INSERT INTO arquivos VALUES (0, 'velho.mp4', 5242880, 1000, 'videos')")
    con.executemany("INSERT INTO meta VALUES (?,?)", (("disco", "T:"), ("fim", 1000.0),
                                                     ("sem_permissao", 0), ("pulados_reparse", 0)))
    con.commit()
    con.close()


def test_foto_antiga_sem_colunas_novas_le_como_desconhecido(tmp_path):
    destino = tmp_path / "foto-T.db"
    _foto_antiga(destino)
    con = foto.abrir(destino)
    try:
        for linhas in (foto.grandes(con), foto.maiores(con), foto.arquivos_da_pasta(con, 0)):
            assert len(linhas) == 1
            assert linhas[0]["nlink"] is None
            assert linhas[0]["nuvem"] is None
        assert foto.ler_meta(con).get("nuvem_bytes") is None
    finally:
        con.close()
