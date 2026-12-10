"""Tabelas `armaz_*` no monitor.db (spec 2026-09-30, secoes 6.3-6.5): resumo
diario, pedidos de varredura, progresso por disco e estado do alerta."""

import ctypes
import time

VARREDURA_MORTA_S = 3600.0
# Folga para o relogio do Windows errado no boot (antes do NTP): um pedido
# marcado ate' 60 s "antes" do boot calculado agora nao e' declarado morto
# por isso -- cai na regra de 1 h.
FOLGA_BOOT_S = 60.0
DIARIAS_POR_DIA_MAX = 3
ESTADOS_DIARIA_QUE_VALEM = ("pendente", "rodando", "concluido", "com_erro")


def boot_em(relogio=time.time):
    """Instante do boot pelo relogio de agora. `GetTickCount64` com restype
    DECLARADO (o padrao c_long e' assinado e vira negativo em 24,9 dias)."""
    funcao = ctypes.windll.kernel32.GetTickCount64
    funcao.restype = ctypes.c_ulonglong
    return relogio() - funcao() / 1000.0


def criar_tabelas(conexao):
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS armaz_discos_dia (dia TEXT, disco TEXT, total INTEGER, "
        "livre INTEGER, usado INTEGER, arquivos INTEGER, pulados_reparse INTEGER, "
        "sem_permissao INTEGER, duracao_s REAL, PRIMARY KEY (dia, disco))")
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS armaz_categorias_dia (dia TEXT, disco TEXT, "
        "categoria TEXT, bytes INTEGER, PRIMARY KEY (dia, disco, categoria))")
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS armaz_caminhos (id INTEGER PRIMARY KEY, "
        "caminho TEXT NOT NULL COLLATE NOCASE UNIQUE)")
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS armaz_pastas_dia (dia TEXT, disco TEXT, "
        "caminho_id INTEGER, bytes INTEGER, PRIMARY KEY (dia, disco, caminho_id))")
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS armaz_pedidos (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "pedido_em REAL, origem TEXT, disco TEXT, estado TEXT, iniciado_em REAL, "
        "concluido_em REAL, erro TEXT)")
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS armaz_progresso (disco TEXT PRIMARY KEY, estado TEXT, "
        "arquivos INTEGER, atualizado_em REAL, erro TEXT)")
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS armaz_alertas (disco TEXT PRIMARY KEY, abaixo INTEGER, desde REAL, "
        "avisado INTEGER, tentativas INTEGER)")
    # Banco ja' criado antes de `avisado`/`tentativas`: as colunas chegam por
    # `banco._migrar_colunas_novas` (roda logo depois desta funcao em
    # `banco.abrir`), que tolera o "duplicate column" de outro processo
    # migrando ao mesmo tempo -- coletor e janela abrem o banco no mesmo logon.
    conexao.commit()


def dia_de(timestamp):
    return time.strftime("%Y-%m-%d", time.localtime(timestamp))


def _ids_dos_caminhos(conexao, caminhos):
    conexao.executemany("INSERT OR IGNORE INTO armaz_caminhos (caminho) VALUES (?)",
                        ((c,) for c in caminhos))
    ids = {}
    for caminho in caminhos:
        ids[caminho] = conexao.execute(
            "SELECT id FROM armaz_caminhos WHERE caminho = ?", (caminho,)).fetchone()[0]
    return ids


def gravar_dia(conexao, dia, disco, resumo):
    ids = _ids_dos_caminhos(conexao, list(resumo["pastas"]))
    with conexao:
        conexao.execute("DELETE FROM armaz_categorias_dia WHERE dia = ? AND disco = ?", (dia, disco))
        conexao.execute("DELETE FROM armaz_pastas_dia WHERE dia = ? AND disco = ?", (dia, disco))
        conexao.execute(
            "INSERT OR REPLACE INTO armaz_discos_dia VALUES (?,?,?,?,?,?,?,?,?)",
            (dia, disco, resumo["total"], resumo["livre"], resumo["usado"], resumo["arquivos"],
             resumo["pulados_reparse"], resumo["sem_permissao"], resumo["duracao_s"]))
        conexao.executemany("INSERT INTO armaz_categorias_dia VALUES (?,?,?,?)",
                            ((dia, disco, c, b) for c, b in resumo["categorias"].items()))
        conexao.executemany("INSERT INTO armaz_pastas_dia VALUES (?,?,?,?)",
                            ((dia, disco, ids[c], b) for c, b in resumo["pastas"].items()))


def ler_dia(conexao, disco, dia):
    linha = conexao.execute(
        "SELECT total, livre, usado, arquivos, pulados_reparse, sem_permissao, duracao_s "
        "FROM armaz_discos_dia WHERE disco = ? AND dia = ?", (disco, dia)).fetchone()
    if linha is None:
        return None
    chaves = ("total", "livre", "usado", "arquivos", "pulados_reparse", "sem_permissao", "duracao_s")
    resultado = dict(zip(chaves, linha))
    resultado["categorias"] = dict(conexao.execute(
        "SELECT categoria, bytes FROM armaz_categorias_dia WHERE disco = ? AND dia = ?", (disco, dia)))
    resultado["pastas"] = dict(conexao.execute(
        "SELECT c.caminho, p.bytes FROM armaz_pastas_dia p JOIN armaz_caminhos c "
        "ON c.id = p.caminho_id WHERE p.disco = ? AND p.dia = ?", (disco, dia)))
    return resultado


def dias(conexao, disco):
    return [l[0] for l in conexao.execute(
        "SELECT dia FROM armaz_discos_dia WHERE disco = ? ORDER BY dia", (disco,))]


_CHAVES_PEDIDO = ("id", "pedido_em", "origem", "disco", "estado", "iniciado_em", "concluido_em", "erro")


def _pedido(linha):
    return dict(zip(_CHAVES_PEDIDO, linha)) if linha is not None else None


def pedir(conexao, agora, origem, disco=None):
    with conexao:
        cursor = conexao.execute(
            "INSERT INTO armaz_pedidos (pedido_em, origem, disco, estado) VALUES (?,?,?,'pendente')",
            (agora, origem, disco))
    return cursor.lastrowid


def proximo_pendente(conexao):
    return _pedido(conexao.execute(
        "SELECT * FROM armaz_pedidos WHERE estado = 'pendente' ORDER BY id LIMIT 1").fetchone())


def marcar(conexao, pedido_id, estado, agora, erro=None):
    with conexao:
        if estado == "rodando":
            conexao.execute("UPDATE armaz_pedidos SET estado = ?, iniciado_em = ? WHERE id = ?",
                            (estado, agora, pedido_id))
        else:
            conexao.execute(
                "UPDATE armaz_pedidos SET estado = ?, concluido_em = ?, erro = ? WHERE id = ?",
                (estado, agora, erro, pedido_id))


def ultimo_pedido(conexao):
    return _pedido(conexao.execute(
        "SELECT * FROM armaz_pedidos ORDER BY id DESC LIMIT 1").fetchone())


def ultimo_pedido_relevante(conexao):
    """Ultimo pedido que nao foi 'ignorado' (um ignorado nao pode esconder um erro)."""
    return _pedido(conexao.execute(
        "SELECT * FROM armaz_pedidos WHERE estado != 'ignorado' ORDER BY id DESC LIMIT 1").fetchone())


def _marcar_morto(conexao, pedido_id, agora, erro):
    """O processo da varredura morreu: o progresso que ele deixou 'rodando'
    ficaria assim para sempre (a faixa diria "varrendo" sem ninguem varrer)."""
    marcar(conexao, pedido_id, "morto", agora, erro=erro)
    with conexao:
        conexao.execute("UPDATE armaz_progresso SET estado = 'erro', erro = 'varredura morta', "
                        "atualizado_em = ? WHERE estado = 'rodando'", (agora,))


def varredura_em_curso(conexao, agora, morta_s=VARREDURA_MORTA_S, boot_em=None):
    """`boot_em`: pedido 'rodando' iniciado antes do boot morreu com a maquina
    (queda de energia, reinicio) -- vira 'morto' na hora, sem esperar 1 h."""
    rodando = _pedido(conexao.execute(
        "SELECT * FROM armaz_pedidos WHERE estado = 'rodando' ORDER BY id DESC LIMIT 1").fetchone())
    if rodando is None:
        return None
    iniciado = rodando["iniciado_em"]
    if boot_em is not None and iniciado is not None and iniciado < boot_em - FOLGA_BOOT_S:
        _marcar_morto(conexao, rodando["id"], agora, "a máquina reiniciou durante a varredura")
        return None
    if iniciado is None or agora - iniciado > morta_s:
        _marcar_morto(conexao, rodando["id"], agora, f"sem conclusao depois de {int(morta_s)} s")
        return None
    return rodando


def houve_diaria(conexao, dia):
    """Diaria 'morta' ou 'ignorada' nao conta: senao uma queda a meia-noite
    custa o dia inteiro sem foto. 'com_erro' conta (a varredura rodou; refazer
    um disco que sempre falha viraria laco o dia todo), e a partir de
    DIARIAS_POR_DIA_MAX pedidos no dia desiste ate' amanha."""
    validas = total = 0
    for pedido_em, estado in conexao.execute(
            "SELECT pedido_em, estado FROM armaz_pedidos WHERE origem = 'diaria'"):
        if dia_de(pedido_em) == dia:
            total += 1
            if estado in ESTADOS_DIARIA_QUE_VALEM:
                validas += 1
    return validas > 0 or total >= DIARIAS_POR_DIA_MAX


def gravar_progresso(conexao, disco, estado, arquivos, agora, erro=None):
    with conexao:
        conexao.execute("INSERT OR REPLACE INTO armaz_progresso VALUES (?,?,?,?,?)",
                        (disco, estado, arquivos, agora, erro))


def ler_progresso(conexao):
    return {l[0]: {"estado": l[1], "arquivos": l[2], "atualizado_em": l[3], "erro": l[4]}
            for l in conexao.execute("SELECT * FROM armaz_progresso")}


def ler_alerta(conexao, disco):
    """`avisado` NULL = linha de antes da coluna (23/10/2026): tratada como
    avisada, para a atualizacao nao reenviar um aviso antigo."""
    linha = conexao.execute("SELECT abaixo, desde, avisado, tentativas FROM armaz_alertas "
                            "WHERE disco = ?", (disco,)).fetchone()
    if linha is None:
        return None
    return {"abaixo": bool(linha[0]), "desde": linha[1],
            "avisado": True if linha[2] is None else bool(linha[2]),
            "tentativas": 0 if linha[3] is None else linha[3]}


def gravar_alerta(conexao, disco, abaixo, desde, avisado=False, tentativas=0):
    with conexao:
        conexao.execute("INSERT OR REPLACE INTO armaz_alertas (disco, abaixo, desde, avisado, tentativas) "
                        "VALUES (?,?,?,?,?)",
                        (disco, 1 if abaixo else 0, desde, 1 if avisado else 0, tentativas))
