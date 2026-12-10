"""Foto completa de um disco (spec 2026-09-30, secao 6.2): so' a ultima
varredura, num SQLite proprio por disco, trocado de uma vez so' ao terminar."""

import os
import sqlite3
import time
from pathlib import Path

from mypc_monitor import local

DIRETORIO_PADRAO = local.pasta_dados() / "armazenamento"

_COLUNAS_PASTA = ("id", "pai", "nome", "bytes", "arquivos", "pastas_filhas",
                  "pequenos_n", "pequenos_bytes", "pequenos_modificado", "modificado_max")


def caminho_foto(disco, diretorio=None):
    diretorio = Path(diretorio) if diretorio is not None else DIRETORIO_PADRAO
    return diretorio / f"foto-{disco.rstrip(':')}.db"


def _criar(conexao):
    conexao.execute(
        "CREATE TABLE pastas (id INTEGER PRIMARY KEY, pai INTEGER, nome TEXT NOT NULL, "
        "bytes INTEGER, arquivos INTEGER, pastas_filhas INTEGER, pequenos_n INTEGER, "
        "pequenos_bytes INTEGER, pequenos_modificado REAL, modificado_max REAL)")
    # `bytes` e' o tamanho do arquivo (o que apagar um nome mostraria); o que
    # ele ocupa no disco depende de `nlink` (>1: outros nomes do mesmo arquivo,
    # NULL: nao medido) e de `nuvem` (1: placeholder so' na nuvem, 0 bytes locais).
    # Foto gravada antes destas colunas fica no disco ate' a varredura seguinte:
    # quem le trata coluna ausente como desconhecido (None).
    conexao.execute(
        "CREATE TABLE arquivos (pasta INTEGER, nome TEXT, bytes INTEGER, "
        "modificado REAL, categoria TEXT, nlink INTEGER, nuvem INTEGER)")
    conexao.execute("CREATE TABLE categorias (categoria TEXT PRIMARY KEY, bytes INTEGER, arquivos INTEGER)")
    conexao.execute("CREATE TABLE meta (chave TEXT PRIMARY KEY, valor)")
    conexao.execute("CREATE TABLE tipos (tipo TEXT PRIMARY KEY, bytes INTEGER, arquivos INTEGER)")
    conexao.execute("CREATE TABLE extensoes (categoria TEXT, extensao TEXT, bytes INTEGER, "
                    "arquivos INTEGER, PRIMARY KEY (categoria, extensao))")


def _gravar_arquivos(conexao, resultado):
    conexao.executemany("INSERT INTO arquivos VALUES (?,?,?,?,?,?,?)", resultado.arquivos)


def gravar(resultado, destino, disco):
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = destino.with_suffix(".tmp")
    if temporario.exists():
        temporario.unlink()
    conexao = sqlite3.connect(temporario)
    try:
        _criar(conexao)
        conexao.executemany(
            "INSERT INTO pastas VALUES (?,?,?,?,?,?,?,?,?,?)",
            ([p[c] for c in _COLUNAS_PASTA] for p in resultado.pastas))
        _gravar_arquivos(conexao, resultado)
        conexao.execute("CREATE INDEX pastas_pai ON pastas(pai)")
        conexao.execute("CREATE INDEX arquivos_pasta ON arquivos(pasta)")
        conexao.execute("CREATE INDEX arquivos_bytes ON arquivos(bytes DESC)")
        conexao.executemany(
            "INSERT INTO categorias VALUES (?,?,?)",
            ((c, v[0], v[1]) for c, v in resultado.categorias.items()))
        conexao.executemany(
            "INSERT INTO extensoes VALUES (?,?,?,?)",
            ((c, e, v[0], v[1]) for (c, e), v in getattr(resultado, "extensoes", {}).items()))
        conexao.executemany(
            "INSERT INTO tipos VALUES (?,?,?)",
            ((t, v[0], v[1]) for t, v in getattr(resultado, "tipos", {}).items()))
        conexao.executemany("INSERT INTO meta VALUES (?,?)", (
            ("disco", disco), ("raiz", resultado.raiz), ("inicio", resultado.inicio),
            ("fim", resultado.fim), ("total_arquivos", resultado.total_arquivos),
            ("pulados_reparse", resultado.pulados_reparse),
            ("sem_permissao", resultado.sem_permissao), ("sumiram", resultado.sumiram),
            ("hardlink_bytes", resultado.hardlink_bytes),
            ("hardlink_arquivos", resultado.hardlink_arquivos),
            ("nuvem_bytes", resultado.nuvem_bytes), ("nuvem_arquivos", resultado.nuvem_arquivos)))
        conexao.commit()
        conexao.close()
    except BaseException:
        conexao.close()
        temporario.unlink(missing_ok=True)
        raise
    _trocar(temporario, destino)


def _trocar(temporario, destino, tentativas=10, espera_s=0.5, dormir=time.sleep):
    """`os.replace` falha com PermissionError se a janela estiver lendo a foto
    naquele instante (o modelo abre e fecha a cada consulta, entao a janela
    de colisao e' curta). Tenta de novo por ate' ~5 s antes de desistir; ao
    desistir, apaga o temporario e a foto anterior continua valendo."""
    for tentativa in range(tentativas):
        try:
            os.replace(temporario, destino)
            return
        except PermissionError:
            if tentativa == tentativas - 1:
                temporario.unlink(missing_ok=True)
                raise
            dormir(espera_s)


def abrir(destino):
    destino = Path(destino)
    if not destino.exists():
        return None
    conexao = sqlite3.connect(destino.resolve().as_uri() + "?mode=ro", uri=True)
    conexao.row_factory = sqlite3.Row
    return conexao


def ler_meta(conexao):
    return {linha["chave"]: linha["valor"] for linha in conexao.execute("SELECT chave, valor FROM meta")}


def ler_categorias(conexao):
    return {linha["categoria"]: (linha["bytes"], linha["arquivos"])
            for linha in conexao.execute("SELECT * FROM categorias")}


def pasta(conexao, pasta_id):
    linha = conexao.execute("SELECT * FROM pastas WHERE id = ?", (pasta_id,)).fetchone()
    return dict(linha) if linha is not None else None


def filhas(conexao, pasta_id):
    return [dict(l) for l in conexao.execute(
        "SELECT * FROM pastas WHERE pai = ? ORDER BY bytes DESC", (pasta_id,))]


def _opcional(linha, coluna):
    return linha[coluna] if coluna in linha.keys() else None


def arquivos_da_pasta(conexao, pasta_id):
    return [{"nome": l["nome"], "bytes": l["bytes"], "modificado": l["modificado"],
             "categoria": l["categoria"], "nlink": _opcional(l, "nlink"), "nuvem": _opcional(l, "nuvem")}
            for l in conexao.execute(
                "SELECT * FROM arquivos WHERE pasta = ? ORDER BY bytes DESC", (pasta_id,))]


def caminhos(conexao):
    """Indice = id da pasta. Pais antes dos filhos (id crescente), entao uma
    passada basta. A raiz leva a barra ("C:\\") para ser um caminho valido."""
    resultado = []
    for linha in conexao.execute("SELECT id, pai, nome FROM pastas ORDER BY id"):
        if linha["pai"] is None:
            resultado.append(linha["nome"] + "\\")
        else:
            pai = resultado[linha["pai"]]
            resultado.append(pai + linha["nome"] if pai.endswith("\\") else pai + "\\" + linha["nome"])
    return resultado


def id_da_pasta(conexao, caminho):
    alvo = caminho.rstrip("\\").lower()
    for indice, atual in enumerate(caminhos(conexao)):
        if atual.rstrip("\\").lower() == alvo:
            return indice
    return None


def _juntar(pasta_caminho, nome):
    return pasta_caminho + nome if pasta_caminho.endswith("\\") else pasta_caminho + "\\" + nome


def _linhas_arquivo(conexao, sql, parametros, lista_caminhos=None):
    lista_caminhos = lista_caminhos if lista_caminhos is not None else caminhos(conexao)
    return [{"caminho": _juntar(lista_caminhos[l["pasta"]], l["nome"]), "bytes": l["bytes"],
             "modificado": l["modificado"], "categoria": l["categoria"], "pasta": l["pasta"],
             "nlink": _opcional(l, "nlink"), "nuvem": _opcional(l, "nuvem")}
            for l in conexao.execute(sql, parametros)]


def grandes(conexao, lista_caminhos=None):
    return _linhas_arquivo(conexao, "SELECT * FROM arquivos", (), lista_caminhos)


def maiores(conexao, n=200, categoria=None, lista_caminhos=None, extensao=None):
    """`lista_caminhos`: qualquer coisa indexavel por id de pasta -- a aba
    passa uma que sobe a trilha so' das pastas destes `n` arquivos.
    `extensao` (".pak", "" = sem extensao) filtra pelo fim do nome, sem caixa."""
    if extensao is None:
        if categoria is None:
            return _linhas_arquivo(conexao, "SELECT * FROM arquivos ORDER BY bytes DESC LIMIT ?", (n,),
                                   lista_caminhos)
        return _linhas_arquivo(
            conexao, "SELECT * FROM arquivos WHERE categoria = ? ORDER BY bytes DESC LIMIT ?",
            (categoria, n), lista_caminhos)
    if categoria is None:
        linhas = conexao.execute("SELECT * FROM arquivos ORDER BY bytes DESC")
    else:
        linhas = conexao.execute(
            "SELECT * FROM arquivos WHERE categoria = ? ORDER BY bytes DESC", (categoria,))
    escolhidas = []
    for linha in linhas:
        if os.path.splitext(linha["nome"])[1].lower() == extensao:
            escolhidas.append(linha)
            if len(escolhidas) >= n:
                break
    lista_caminhos = lista_caminhos if lista_caminhos is not None else caminhos(conexao)
    return [{"caminho": _juntar(lista_caminhos[l["pasta"]], l["nome"]), "bytes": l["bytes"],
             "modificado": l["modificado"], "categoria": l["categoria"], "pasta": l["pasta"],
             "nlink": _opcional(l, "nlink"), "nuvem": _opcional(l, "nuvem")}
            for l in escolhidas]


def pastas_acima(conexao, limiar):
    lista = caminhos(conexao)
    return {lista[l["id"]]: l["bytes"] for l in conexao.execute(
        "SELECT id, bytes FROM pastas WHERE bytes >= ?", (limiar,))}


def ler_tipos(conexao):
    """{tipo: (bytes, arquivos)}; foto anterior ao recurso (sem a tabela) da' {}."""
    try:
        return {linha["tipo"]: (linha["bytes"], linha["arquivos"])
                for linha in conexao.execute("SELECT * FROM tipos")}
    except Exception:
        return {}


def ler_extensoes(conexao, categoria=None, aceitar=None):
    """[{"extensao", "bytes", "arquivos"}] do maior para o menor, somando as
    categorias; `categoria` restringe a uma, `aceitar(ext)` filtra. Foto
    anterior ao recurso (sem a tabela) da' None: nao medido, nao "vazio"."""
    try:
        if categoria is None:
            linhas = conexao.execute(
                "SELECT extensao, SUM(bytes) AS bytes, SUM(arquivos) AS arquivos "
                "FROM extensoes GROUP BY extensao").fetchall()
        else:
            linhas = conexao.execute(
                "SELECT extensao, bytes, arquivos FROM extensoes WHERE categoria = ?",
                (categoria,)).fetchall()
    except sqlite3.OperationalError:
        return None
    saida = [{"extensao": l["extensao"], "bytes": l["bytes"] or 0, "arquivos": l["arquivos"] or 0}
             for l in linhas if aceitar is None or aceitar(l["extensao"])]
    saida.sort(key=lambda l: (-l["bytes"], l["extensao"]))
    return saida
