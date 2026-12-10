"""Espaco por tipo de arquivo: classificacao pela extensao, soma na varredura
(todos os arquivos, inclusive os menores que 1 MiB), gravacao na foto e o
relatorio por disco (tabela, grafico na janela e exportacao HTML)."""

import os

from mypc_monitor.armazenamento import foto, tipos, varredura

MB = 1024 * 1024


def escrever(caminho, tamanho):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with open(caminho, "wb") as f:
        f.truncate(tamanho)


def test_classifica_pela_extensao_sem_caixa():
    assert tipos.classificar("filme.MKV") == "videos"
    assert tipos.classificar("faixa.flac") == "musicas"
    assert tipos.classificar("win11.iso") == "imagens_de_disco"
    assert tipos.classificar("disco.vhdx") == "imagens_de_disco"
    assert tipos.classificar("setup.exe") == "programas"
    assert tipos.classificar("pacote.msi") == "instaladores"
    assert tipos.classificar("backup.7z") == "compactados"
    assert tipos.classificar("relatorio.pdf") == "documentos"
    assert tipos.classificar("foto.heic") == "imagens"
    assert tipos.classificar("sem_extensao") == "outros"
    assert tipos.classificar("biblioteca.dll") == "programas"
    assert tipos.classificar("dados.bin") == "outros"


def test_todo_tipo_tem_rotulo_e_cor():
    for tipo in tipos.TIPOS:
        assert tipos.ROTULOS[tipo]
        assert tipos.CORES[tipo].startswith("#")


def test_varredura_soma_por_tipo_inclusive_arquivos_pequenos(tmp_path):
    escrever(tmp_path / "a" / "grande.mp4", 3 * MB)
    escrever(tmp_path / "a" / "pequeno.mp4", 1000)
    escrever(tmp_path / "b" / "x.iso", 2 * MB)
    escrever(tmp_path / "b" / "musica.mp3", 500)
    resultado = varredura.varrer(str(tmp_path))
    assert resultado.tipos["videos"] == [3 * MB + 1000, 2]
    assert resultado.tipos["imagens_de_disco"] == [2 * MB, 1]
    assert resultado.tipos["musicas"] == [500, 1]
    assert resultado.tipos["instaladores"] == [0, 0]


def test_foto_grava_e_le_os_tipos(tmp_path):
    escrever(tmp_path / "d" / "a.zip", 2 * MB)
    resultado = varredura.varrer(str(tmp_path / "d"))
    destino = tmp_path / "foto-Q.db"
    foto.gravar(resultado, destino, "Q:")
    con = foto.abrir(destino)
    try:
        lidos = foto.ler_tipos(con)
    finally:
        con.close()
    assert lidos["compactados"] == (2 * MB, 1)
    assert lidos["videos"] == (0, 0)


def test_foto_antiga_sem_tabela_de_tipos_devolve_vazio(tmp_path):
    import sqlite3
    destino = tmp_path / "foto-Q.db"
    sqlite3.connect(destino).close()
    con = foto.abrir(destino)
    try:
        assert foto.ler_tipos(con) == {}
    finally:
        con.close()


def _duas_fotos(tmp_path):
    for disco, arquivos in (("Q", {"v.mp4": 4 * MB, "s.msi": MB}), ("R", {"i.iso": 3 * MB})):
        raiz = tmp_path / ("raiz" + disco)
        for nome, tamanho in arquivos.items():
            escrever(raiz / nome, tamanho)
        foto.gravar(varredura.varrer(str(raiz)), foto.caminho_foto(disco + ":", tmp_path), disco + ":")


def test_resumo_por_disco_e_total(tmp_path):
    _duas_fotos(tmp_path)
    relatorio = tipos.relatorio(tmp_path)
    assert sorted(relatorio["discos"]) == ["Q:", "R:"]
    assert relatorio["discos"]["Q:"]["videos"] == (4 * MB, 1)
    assert relatorio["total"]["videos"] == (4 * MB, 1)
    assert relatorio["total"]["imagens_de_disco"] == (3 * MB, 1)
    assert relatorio["total"]["instaladores"] == (MB, 1)
    linhas = tipos.linhas(relatorio["total"])
    assert [l[0] for l in linhas][:3] == ["videos", "imagens_de_disco", "instaladores"]
    assert abs(sum(l[3] for l in linhas) - 1.0) < 1e-9


def test_relatorio_sem_fotos_e_vazio(tmp_path):
    relatorio = tipos.relatorio(tmp_path)
    assert relatorio["discos"] == {}
    assert all(v == (0, 0) for v in relatorio["total"].values())


def test_exporta_html_com_tabela_e_grafico(tmp_path):
    _duas_fotos(tmp_path)
    saida = tmp_path / "tipos.html"
    tipos.exportar_html(tipos.relatorio(tmp_path), saida, agora=0)
    texto = saida.read_text(encoding="utf-8")
    assert texto.startswith("<!DOCTYPE html>")
    assert "<svg" in texto and "<table" in texto
    assert "Vídeos" in texto and "Imagens de disco (ISO, VHD)" in texto
    assert "Q:" in texto and "R:" in texto
    assert "4,0 MB" in texto


def test_html_escapa_o_nome_do_disco(tmp_path):
    relatorio = {"discos": {"<x>": {t: (0, 0) for t in tipos.TIPOS}},
                 "total": {t: (0, 0) for t in tipos.TIPOS}}
    saida = tmp_path / "t.html"
    tipos.exportar_html(relatorio, saida, agora=0)
    assert "<x>" not in saida.read_text(encoding="utf-8")


def test_cli_tipos_imprime_e_exporta(tmp_path, capsys):
    import monitor
    _duas_fotos(tmp_path)
    saida = tmp_path / "x.html"
    codigo = monitor.main(["tipos", "--fotos", str(tmp_path), "--html", str(saida)])
    assert codigo == 0
    assert "Imagens de disco" in capsys.readouterr().out
    assert saida.exists()
