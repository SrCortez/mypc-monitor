"""Conserto dos dados ja gravados (auditoria de 22/10/2026, Task 4).

As Tasks 1-3 corrigiram o codigo; isto corrige o que o codigo antigo ja
gravou no banco de producao. Tres passos, nesta ordem, todos idempotentes:

  (a) `amostras_5s`: troca por NULL os zeros impossiveis da Task 2
      (`sensores.valor_impossivel` -- temperatura <= 0, `cpu_clock = 0`).
      O teste e' feito por uma funcao SQL que chama `valor_impossivel` sobre
      o valor DESESCALADO, entao a regra e' a mesma da leitura, com a escala
      de `campos.py` (o 0 escalado continua 0, e 0 RPM ou 0% de GPU ficam).
  (b) `amostras_1min`: reagrega, com o `agregacao.resumir` atual, todo minuto
      JA RESUMIDO que ainda tem bruto -- e so' grava os que mudam. Minuto com
      bruto e sem resumo fica para o coletor (e' o lote dele); minuto sem
      bruto (podado) fica como esta, porque nada o recalcula. Roda depois de
      (a) para os minutos ja sairem sem os zeros; na simulacao os zeros sao
      tirados em memoria pela mesma regra, para a previsao bater.
  (c) `sessoes`: refaz as linhas `origem='event_log'` com o leitor corrigido
      da Task 1, numa transacao so', sem tocar em `origem='coletor'`.

Sobre (c), o que o brief nao previa e a sondagem do banco real mostrou em
23/10/2026: o Event Log desta maquina comeca em 25/08 08:54, e o banco tem
sessoes `event_log` desde 15/08. Apagar TODAS e regravar so' o que o log
ainda cobre perderia dez dias de historico que nada recupera (o log rola).
Por isso o corte e' o PRIMEIRO BOOT LIDO: as linhas com `inicio` a partir
dele sao apagadas e substituidas pela derivacao nova (que comeca exatamente
ali -- `derivar` so' abre sessao num boot); as anteriores ficam. Isso tambem
protege contra uma leitura parcial: `eventos.ler` nunca levanta e devolve o
que leu ate a falha, que e' a parte mais NOVA do log (leitura reversa); o
corte anda junto e so' se substitui o que foi relido inteiro.

A sessao em curso sai com `fim = agora` e `motivo_fim = NULL`, a mesma
forma que o coletor grava -- `banco.inicio_sessao_aberta` a encontra e o
coletor, ao voltar, rele dali.

Sem `aplicar`, so' le (conexao `mode=ro`) e relata o que faria. Com
`aplicar`: recusa se qualquer guarda disser que o coletor roda (ou nao
souber dizer), toma a trava do coletor durante a escrita, e faz a copia de
seguranca com a API de backup do SQLite antes da primeira escrita.
"""

import datetime as dt
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

from mypc_monitor import agregacao, banco, campos, eventos, instalacao, instancia, sensores, sessoes
from mypc_monitor.gui import modelo_sessoes

CAMPOS_COM_ZERO_IMPOSSIVEL = tuple(sensores.TEMPERATURAS_SEM_ZERO) + tuple(sensores.CLOCKS_SEM_ZERO)

# Subcomandos do `monitor.py` que ESCREVEM no banco. O brief pedia so'
# `coletar`; o importador do SRUM e a varredura de discos sao processos filhos
# do coletor que podem sobreviver alguns segundos a ele.
SUBCOMANDOS_QUE_ESCREVEM = ("coletar", "importar-srum", "varrer-discos")

DIAS_DO_RELATORIO = 14
SEGUNDOS_POR_LOTE = 86400
# A copia precisa caber com folga: disco cheio no meio do backup deixaria um
# arquivo pela metade com cara de copia.
FOLGA_DE_ESPACO = 1.2


def escrever_no_console(texto=""):
    # pythonw.exe: sys.stdout vale None (armadilha ja paga).
    if sys.stdout is not None:
        print(texto)


# --- (a) zeros impossiveis --------------------------------------------------

def _registrar_regra(conexao):
    def impossivel(campo, inteiro):
        valor = campos.desescalar(inteiro, campos.FATORES[campo])
        return 1 if sensores.valor_impossivel(campo, valor) else 0

    conexao.create_function("conserto_impossivel", 2, impossivel, deterministic=True)


def _condicao(campo):
    return f"{campo} IS NOT NULL AND conserto_impossivel('{campo}', {campo})"


def contar_zeros(conexao):
    _registrar_regra(conexao)
    return {
        campo: conexao.execute(
            f"SELECT COUNT(*) FROM amostras_5s WHERE {_condicao(campo)}"
        ).fetchone()[0]
        for campo in CAMPOS_COM_ZERO_IMPOSSIVEL
    }


def anular_zeros(conexao):
    _registrar_regra(conexao)
    with conexao:
        for campo in CAMPOS_COM_ZERO_IMPOSSIVEL:
            conexao.execute(f"UPDATE amostras_5s SET {campo} = NULL WHERE {_condicao(campo)}")


# --- (b) reagregacao --------------------------------------------------------

def _fator(coluna):
    return campos.FATORES[coluna.rsplit("_", 1)[0]]


def _escalado(resumo):
    return tuple(campos.escalar(resumo.get(c), _fator(c)) for c in agregacao.COLUNAS)


def _sem_impossiveis(linha):
    return {
        nome: (None if nome != "timestamp" and sensores.valor_impossivel(nome, valor) else valor)
        for nome, valor in linha.items()
    }


def minutos_divergentes(conexao):
    """`(conferidos, divergentes, sem_resumo)`: quantos minutos tem bruto E
    resumo, a lista `(minuto, resumo_novo)` dos que mudariam, e quantos tem
    bruto mas ainda nao tem resumo (ficam para o coletor).

    Le em lotes de um dia (alinhados a minuto) -- o bruto inteiro em dicts nao
    caberia com folga na memoria."""
    primeiro, ultimo = conexao.execute(
        "SELECT MIN(timestamp), MAX(timestamp) FROM amostras_5s"
    ).fetchone()
    if primeiro is None:
        return 0, [], 0
    colunas = ", ".join(agregacao.COLUNAS)
    conferidos, sem_resumo, divergentes = 0, 0, []
    inicio = agregacao.minuto_de(primeiro)
    while inicio <= ultimo:
        limite = inicio + SEGUNDOS_POR_LOTE
        linhas = banco.ler_intervalo_semiaberto(conexao, inicio, limite)
        gravados = {
            registro[0]: tuple(registro[1:])
            for registro in conexao.execute(
                f"SELECT minuto, {colunas} FROM amostras_1min "
                "WHERE minuto >= ? AND minuto < ?", (inicio, limite),
            )
        }
        for minuto, do_minuto in sorted(agregacao.agrupar_por_minuto(linhas).items()):
            atual = gravados.get(minuto)
            if atual is None:
                sem_resumo += 1
                continue
            conferidos += 1
            resumo = agregacao.resumir([_sem_impossiveis(l) for l in do_minuto])
            if _escalado(resumo) != atual:
                divergentes.append((minuto, resumo))
        inicio = limite
    return conferidos, divergentes, sem_resumo


# --- (c) sessoes ------------------------------------------------------------

def _todas_as_sessoes(conexao):
    return [
        {"inicio": r[0], "fim": r[1], "estado": r[2], "origem": r[3], "motivo_fim": r[4]}
        for r in conexao.execute(
            "SELECT inicio, fim, estado, origem, motivo_fim FROM sessoes ORDER BY inicio, estado"
        )
    ]


def planejar_sessoes(conexao, eventos_lidos, agora):
    """`None` se nao ha boot nenhum nos eventos (nada a refazer com
    seguranca). Senao, o plano: corte, linhas a apagar, a manter, novas."""
    boots = [e["quando"] for e in eventos_lidos if e["tipo"] == "boot"]
    if not boots:
        return None
    corte = min(boots)
    # A mesma regra do coletor: a sessao que caiu termina no ultimo sinal de
    # vida (spec 2026-10-23, §3a.1). So' le -- vale na simulacao (`mode=ro`).
    novas = sessoes.derivar(
        eventos_lidos, agora,
        ultimo_sinal=lambda a, b: banco.ultimo_sinal_de_vida(conexao, a, b),
    )
    fora = [i for i in novas if i["inicio"] < corte or i["origem"] != sessoes.ORIGEM_EVENT_LOG]
    if fora:
        raise RuntimeError(f"derivacao com {len(fora)} intervalo(s) fora do corte -- nada foi gravado")
    todas = _todas_as_sessoes(conexao)
    do_log = [s for s in todas if s["origem"] == sessoes.ORIGEM_EVENT_LOG]
    mantidas = [s for s in do_log if s["inicio"] < corte]
    return {
        "corte": corte,
        "todas": todas,
        "apagar": [s for s in do_log if s["inicio"] >= corte],
        "mantidas": mantidas,
        "atravessam": [s for s in mantidas if s["fim"] > corte],
        "outras": [s for s in todas if s["origem"] != sessoes.ORIGEM_EVENT_LOG],
        "novas": novas,
    }


def quedas_que_mudam(plano):
    """`[(inicio, fim_antigo, fim_novo)]` das sessoes `ligado` que terminam
    em `inesperado` na derivacao nova e cujo `fim` muda em relacao a linha
    gravada com o mesmo `inicio` (spec 2026-10-23, §3a.1: a queda termina no
    ultimo sinal de vida, nao no boot seguinte). Ordenado por `inicio`."""
    antigas = {s["inicio"]: s for s in plano["apagar"] if s["estado"] == "ligado"}
    mudam = []
    for nova in plano["novas"]:
        if nova["estado"] != "ligado" or nova["motivo_fim"] != sessoes.MOTIVO_INESPERADO:
            continue
        antiga = antigas.get(nova["inicio"])
        if antiga is not None and antiga["fim"] != nova["fim"]:
            mudam.append((nova["inicio"], antiga["fim"], nova["fim"]))
    return sorted(mudam)


def _impressao_do_coletor(conexao):
    return conexao.execute(
        "SELECT COUNT(*), TOTAL(inicio), TOTAL(fim) FROM sessoes WHERE origem != ?",
        (sessoes.ORIGEM_EVENT_LOG,),
    ).fetchone()


def aplicar_sessoes(conexao, plano):
    """Uma transacao: apaga as `event_log` a partir do corte e grava as
    novas. Se as linhas das outras origens mudarem no caminho, desfaz tudo."""
    antes = _impressao_do_coletor(conexao)
    with conexao:
        conexao.execute(
            "DELETE FROM sessoes WHERE origem = ? AND inicio >= ?",
            (sessoes.ORIGEM_EVENT_LOG, plano["corte"]),
        )
        # Mesmo SQL de `banco.gravar_intervalo`, sem o commit por linha.
        conexao.executemany(
            "INSERT OR REPLACE INTO sessoes "
            "(inicio, fim, estado, origem, motivo_fim) VALUES (?, ?, ?, ?, ?)",
            [
                (float(i["inicio"]), float(i["fim"]), i["estado"], i["origem"], i.get("motivo_fim"))
                for i in plano["novas"]
            ],
        )
        if _impressao_do_coletor(conexao) != antes:
            raise RuntimeError("as sessoes do coletor mudariam -- transacao desfeita")


def ligado_por_dia(intervalos, agora, dias=DIAS_DO_RELATORIO):
    """`[(dia, ligado_s)]` com a mesma conta da aba Sessoes."""
    desde = modelo_sessoes.meia_noite(agora - (dias - 1) * modelo_sessoes.SEGUNDOS_POR_DIA)
    recorte = [i for i in intervalos if i["fim"] >= desde and i["inicio"] <= agora]
    return [(d["dia"], d["ligado_s"]) for d in modelo_sessoes.somar_por_dia(recorte, desde, agora)]


def _contar_por_estado(linhas):
    contagem = {}
    for linha in linhas:
        if linha["origem"] == sessoes.ORIGEM_EVENT_LOG:
            contagem[linha["estado"]] = contagem.get(linha["estado"], 0) + 1
    return contagem


# --- guardas ----------------------------------------------------------------

def e_escritor(linha_de_comando):
    """True se a linha de comando e' um `monitor.py` com subcomando que
    escreve no banco. Compara o NOME do arquivo: `monitor_sistema.py coletar`
    (outro programa) nao conta."""
    if not linha_de_comando:
        return False
    partes = [str(p) for p in linha_de_comando]
    tem_monitor = any(Path(p).name.lower() == "monitor.py" for p in partes)
    return tem_monitor and any(p.lower() in SUBCOMANDOS_QUE_ESCREVEM for p in partes)


def _listar_processos():
    import psutil

    for processo in psutil.process_iter(["pid", "name", "cmdline"]):
        info = processo.info
        yield info.get("pid"), info.get("name"), info.get("cmdline")


def motivos_para_recusar(coletor_rodando=None, ler_tarefas=None, listar_processos=None,
                         meu_pid=None):
    """Lista de motivos para NAO escrever; vazia = pode. Qualquer guarda que
    falha conta como motivo: "nao sei se o coletor roda" e' recusa.

    As tres guardas existem porque o coletor de producao de 23/10/2026 roda o
    codigo antigo, SEM o mutex: `coletor_rodando()` daria False com ele
    rodando."""
    coletor_rodando = coletor_rodando if coletor_rodando is not None else instancia.coletor_rodando
    if ler_tarefas is None:
        def ler_tarefas():
            return instalacao.ler_tarefas_agendadas(nomes=(instalacao.NOME_TAREFA_COLETOR,))
    listar_processos = listar_processos if listar_processos is not None else _listar_processos
    meu_pid = meu_pid if meu_pid is not None else os.getpid()

    motivos = []
    try:
        if coletor_rodando():
            motivos.append("o mutex do coletor esta tomado: ha um coletor rodando nesta sessao")
    except Exception as erro:
        motivos.append(f"nao consegui consultar o mutex do coletor -- {erro}")
    try:
        for tarefa in ler_tarefas():
            if tarefa.get("Nome") == instalacao.NOME_TAREFA_COLETOR and tarefa.get("Estado") == "Running":
                motivos.append(f"a tarefa agendada '{instalacao.NOME_TAREFA_COLETOR}' esta rodando")
    except Exception as erro:
        motivos.append(f"nao consegui consultar o Agendador de Tarefas -- {erro}")
    try:
        for pid, nome, linha in listar_processos():
            if pid == meu_pid:
                continue
            if linha is None:
                if str(nome or "").lower().startswith("python"):
                    motivos.append(
                        f"nao consegui ler a linha de comando de {nome} (PID {pid}) -- "
                        "pode ser um coletor"
                    )
                continue
            if e_escritor(linha):
                motivos.append(f"o processo {pid} esta rodando: {' '.join(str(p) for p in linha)}")
    except Exception as erro:
        motivos.append(f"nao consegui listar os processos -- {erro}")
    return motivos


# --- copia de seguranca -----------------------------------------------------

def caminho_da_copia(caminho_db, agora):
    """`<pasta do banco>\\backup\\<nome>-AAAAMMDD-HHMM.db` -- para o banco
    padrao, `<pasta de dados>\\backup\\monitor-AAAAMMDD-HHMM.db`. Nunca
    sobrescreve: uma segunda rodada no mesmo minuto ganha `-2`."""
    caminho_db = Path(caminho_db)
    pasta = caminho_db.parent / "backup"
    base = f"{caminho_db.stem}-{dt.datetime.fromtimestamp(agora).strftime('%Y%m%d-%H%M')}"
    candidato = pasta / f"{base}.db"
    numero = 2
    while candidato.exists():
        candidato = pasta / f"{base}-{numero}.db"
        numero += 1
    return candidato


def _contagens(conexao):
    return tuple(
        conexao.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0]
        for tabela in ("amostras_5s", "amostras_1min", "sessoes")
    )


def fazer_copia(caminho_db, agora):
    caminho_db = Path(caminho_db)
    destino = caminho_da_copia(caminho_db, agora)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tamanho = caminho_db.stat().st_size
    wal = caminho_db.with_name(caminho_db.name + "-wal")
    if wal.exists():
        tamanho += wal.stat().st_size
    livre = shutil.disk_usage(destino.parent).free
    if livre < tamanho * FOLGA_DE_ESPACO:
        raise RuntimeError(
            f"espaco insuficiente para a copia em {destino.parent}: "
            f"{livre / 2**20:.0f} MB livres para {tamanho / 2**20:.0f} MB"
        )
    fonte = sqlite3.connect(caminho_db, timeout=30)
    try:
        alvo = sqlite3.connect(destino)
        try:
            fonte.backup(alvo)
        finally:
            alvo.close()
        esperado = _contagens(fonte)
    finally:
        fonte.close()
    conferir = sqlite3.connect(destino)
    try:
        estado = conferir.execute("PRAGMA quick_check").fetchone()[0]
        obtido = _contagens(conferir)
    finally:
        conferir.close()
    if estado != "ok" or obtido != esperado:
        raise RuntimeError(f"a copia {destino} nao confere (quick_check={estado}, {obtido} x {esperado})")
    return destino


# --- relatorio e execucao ---------------------------------------------------

def _horas(segundos):
    return f"{segundos / 3600:5.1f} h"


def _quando(instante):
    return dt.datetime.fromtimestamp(instante).strftime("%d/%m/%Y %H:%M:%S")


def _relatar_dias(escrever, antes, depois, rotulo_depois):
    escrever(f"    {'dia':<10}  {'ligado antes':>12}  {rotulo_depois:>14}  {'diferenca':>10}")
    for (dia, a), (_, d) in zip(antes, depois):
        escrever(f"    {dia:<10}  {_horas(a):>12}  {_horas(d):>14}  {(d - a) / 3600:+9.1f} h")


def executar(caminho_db=None, aplicar=False, evtx=None, ler_eventos=None, agora=None,
             motivos_para_recusar=None, tomar=None, soltar=None, escrever=None):
    """0 = feito (ou simulado); 1 = recusado ou falhou."""
    escrever = escrever if escrever is not None else escrever_no_console
    caminho = Path(caminho_db) if caminho_db is not None else banco.CAMINHO_PADRAO
    if not caminho.exists():
        escrever(f"RECUSADO: o banco {caminho} nao existe")
        return 1
    if evtx is not None and not Path(evtx).exists():
        escrever(f"RECUSADO: o arquivo {evtx} nao existe")
        return 1
    agora = agora if agora is not None else time.time()
    if ler_eventos is None:
        def ler_eventos():
            return eventos.ler(fonte=evtx)

    escrever(f"Banco: {caminho}")
    escrever(f"Eventos: {'Event Log System vivo' if evtx is None else evtx}")
    escrever("Modo: " + ("APLICAR" if aplicar else "SIMULACAO (nada sera gravado; use --aplicar)"))
    lidos = ler_eventos()
    if not any(e["tipo"] == "boot" for e in lidos):
        escrever(f"RECUSADO: nao li nenhum boot do Event Log ({len(lidos)} eventos) -- "
                 "sem isso as sessoes nao podem ser refeitas")
        return 1

    if not aplicar:
        conexao = banco.abrir_leitura(caminho)
        try:
            _passos(conexao, lidos, agora, False, escrever)
        finally:
            conexao.close()
        return 0

    motivos = (motivos_para_recusar if motivos_para_recusar is not None
               else globals()["motivos_para_recusar"])()
    if motivos:
        for motivo in motivos:
            escrever(f"RECUSADO: {motivo}")
        escrever("Pare o coletor (e a tarefa agendada) antes de rodar com --aplicar.")
        return 1
    tomar = tomar if tomar is not None else instancia.tomar
    soltar = soltar if soltar is not None else instancia.soltar
    try:
        trava = tomar()
    except Exception as erro:
        escrever(f"RECUSADO: nao consegui tomar a trava do coletor -- {erro}")
        return 1
    if trava is None:
        escrever("RECUSADO: a trava do coletor ja esta tomada por outro processo")
        return 1
    try:
        copia = fazer_copia(caminho, agora)
        escrever(f"Copia de seguranca: {copia}")
        conexao = banco.abrir(caminho)
        try:
            _passos(conexao, lidos, agora, True, escrever)
        finally:
            conexao.close()
    except Exception as erro:
        escrever(f"FALHOU: {type(erro).__name__}: {erro}")
        return 1
    finally:
        soltar(trava)
    escrever("Concluido.")
    return 0


def _passos(conexao, lidos, agora, aplicar, escrever):
    rotulo = "depois" if aplicar else "depois (previsto)"

    # (a)
    escrever("")
    escrever("(a) zeros impossiveis em amostras_5s -> NULL")
    antes = contar_zeros(conexao)
    if aplicar:
        anular_zeros(conexao)
        depois = contar_zeros(conexao)
    else:
        depois = {campo: 0 for campo in antes}
    for campo in CAMPOS_COM_ZERO_IMPOSSIVEL:
        escrever(f"    {campo}: {antes[campo]} antes, {depois[campo]} {rotulo}")

    # (b)
    escrever("")
    escrever("(b) reagregacao de amostras_1min a partir do bruto")
    conferidos, divergentes, sem_resumo = minutos_divergentes(conexao)
    escrever(f"    minutos com bruto e resumo: {conferidos}")
    escrever(f"    minutos com bruto ainda sem resumo (ficam para o coletor): {sem_resumo}")
    escrever(f"    minutos diferentes do resumo atual: {len(divergentes)} antes")
    if aplicar:
        for minuto, resumo in divergentes:
            banco.gravar_minuto(conexao, minuto, resumo)
        _, restantes, _ = minutos_divergentes(conexao)
        escrever(f"    minutos regravados: {len(divergentes)}")
        escrever(f"    minutos diferentes do resumo atual: {len(restantes)} depois")

    # (c)
    escrever("")
    escrever("(c) sessoes origem='event_log' refeitas pelo leitor corrigido")
    plano = planejar_sessoes(conexao, lidos, agora)
    escrever(f"    eventos lidos: {len(lidos)}; corte (primeiro boot lido): {_quando(plano['corte'])}")
    escrever(f"    linhas event_log antes do corte, mantidas: {len(plano['mantidas'])}")
    if plano["atravessam"]:
        escrever(f"    ATENCAO: {len(plano['atravessam'])} linha(s) mantida(s) terminam depois do corte:")
        for s in plano["atravessam"]:
            escrever(f"      {s['estado']} {_quando(s['inicio'])} -> {_quando(s['fim'])}")
    escrever(f"    linhas event_log a partir do corte: {len(plano['apagar'])} apagadas, "
             f"{len(plano['novas'])} gravadas")
    escrever(f"    linhas de outras origens (coletor), intocadas: {len(plano['outras'])}")
    quedas = quedas_que_mudam(plano)
    escrever(f"    quedas (inesperado) que passam a terminar no ultimo sinal de vida: {len(quedas)}")
    for inicio, fim_antigo, fim_novo in quedas:
        escrever(f"      inicio {_quando(inicio)}: fim {_quando(fim_antigo)} -> "
                 f"{_quando(fim_novo)}  ({(fim_novo - fim_antigo) / 3600:+.1f} h)")
    antes_dias = ligado_por_dia(plano["todas"], agora)
    previstas = plano["outras"] + plano["mantidas"] + plano["novas"]
    if aplicar:
        aplicar_sessoes(conexao, plano)
        apos = _todas_as_sessoes(conexao)
    else:
        apos = previstas
    escrever(f"    event_log por estado: {_contar_por_estado(plano['todas'])} antes, "
             f"{_contar_por_estado(apos)} {rotulo}")
    escrever(f"    ligado por dia, ultimos {DIAS_DO_RELATORIO} dias (mesma conta da aba Sessoes):")
    _relatar_dias(escrever, antes_dias, ligado_por_dia(apos, agora), rotulo)
