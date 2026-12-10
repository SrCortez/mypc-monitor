"""Schema, gravacao, leitura e poda do SQLite.

Fica na pasta de dados de `local.py` -- de preferencia fora do disco do sistema e
nunca dentro de pasta sincronizada com nuvem: um SQLite aberto por um coletor
24/7 e' exatamente o arquivo que um sincronizador copia pela metade.

Valores sao INTEGER escalados (ver mypc_monitor/campos.py), nao REAL.
"""

import sqlite3
import sys
from pathlib import Path

from mypc_monitor import agregacao, campos, sessoes
from mypc_monitor.armazenamento import historico as historico_armazenamento
from mypc_monitor import local

CAMINHO_PADRAO = local.pasta_dados() / "monitor.db"

RETENCAO_5S_S = 365 * 24 * 3600

# Processos (spec 2026-09-16). O codigo da metrica vai para `processos_5s`; o
# bit vai para a mascara de `processos_leituras`, que diz o que foi MEDIDO.
METRICAS_PROCESSOS = {"cpu": 1, "memoria": 2, "gpu": 3}
BITS_PROCESSOS = {"cpu": 1, "memoria": 2, "gpu": 4}
# Emenda de 16/09/2026: fator 10 (a convencao antiga de `campos.py`) cortava
# qualquer GPU abaixo de 0,05% para zero -- 11 de 46 entradas do top de GPU,
# medido nesta maquina. Fator 100 guarda precisao de 0,01%; memoria continua
# em inteiro (MB).
FATORES_PROCESSOS = {"cpu": 100, "memoria": 1, "gpu": 100}

# Picos de CPU (spec 2026-10-16). `cpu_sem_dono` e' um percentual por amostra
# (fator 10, como as outras colunas de CPU); a CPU de cada processo da foto usa
# o fator 100 de `FATORES_PROCESSOS["cpu"]`. As fotos duram 30 dias,
# independente da retencao dos sensores.
FATOR_CPU_SEM_DONO = 10
FATOR_CPU_FOTO = 100
RETENCAO_PICOS_S = 30 * 24 * 3600


def abrir(caminho=None):
    """Abre em WAL: o coletor escreve 24/7 enquanto a interface le. Sem WAL,
    no journal padrao, escritor e leitor se bloqueiam -- e sao dois processos
    separados de proposito. `synchronous=NORMAL` e' o par recomendado do WAL:
    evita um fsync por commit sem risco de corrupcao (no pior caso perde-se a
    ultima amostra numa queda de energia, o que para dado de monitoramento e'
    irrelevante).

    `timestamp` e' REAL, nao INTEGER de segundos, apesar de o resto da tabela
    ser inteiro: como e' PRIMARY KEY, truncar para segundo faria duas amostras
    do mesmo segundo colidirem e uma sobrescrever a outra em silencio. Os 2
    bytes extras por linha compram essa garantia.
    """
    caminho = Path(caminho) if caminho is not None else CAMINHO_PADRAO
    caminho.parent.mkdir(parents=True, exist_ok=True)
    # `timeout=30` (o padrao e' 5 s): coletor e importador do SRUM sao dois
    # processos escrevendo no mesmo banco. Esperar a trava do outro por um
    # tique custa um atraso; desistir custa uma amostra de sensor, que nada
    # recupera depois (regra 2).
    conexao = sqlite3.connect(caminho, timeout=30)
    # `PRAGMA journal_mode` DEVOLVE o modo resultante e falha em SILENCIO: a
    # troca para WAL exige acesso exclusivo ao arquivo, e com outra conexao
    # aberta o SQLite simplesmente mantem o modo antigo, sem erro. Conferir o
    # retorno e' a unica forma de saber que a protecao nao pegou.
    modo = conexao.execute("PRAGMA journal_mode=WAL").fetchone()[0]
    if str(modo).lower() != "wal":
        # Sem console (tarefa agendada via pythonw.exe), sys.stderr e' None
        # e print(..., file=None) cai no sys.stdout, tambem None, levantando
        # RuntimeError ("lost sys.stdout") -- exatamente o cenario em que
        # este aviso mais precisa sobreviver (o coletor 24/7 nao tem console).
        if sys.stderr is not None:
            print(
                f"AVISO: banco nao entrou em modo WAL (ficou em '{modo}') -- "
                "coletor e interface podem se bloquear",
                file=sys.stderr,
            )
    conexao.execute("PRAGMA synchronous=NORMAL")
    colunas = ", ".join(f"{nome} INTEGER" for nome in campos.NOMES)
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS amostras_5s ("
        "timestamp REAL PRIMARY KEY, " + colunas + ")"
    )
    conexao.commit()
    colunas_minuto = ", ".join(f"{nome} INTEGER" for nome in agregacao.COLUNAS)
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS amostras_1min ("
        "minuto INTEGER PRIMARY KEY, " + colunas_minuto + ")"
    )
    conexao.commit()
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS sessoes ("
        "inicio REAL, fim REAL, estado TEXT, origem TEXT, motivo_fim TEXT, "
        "PRIMARY KEY (inicio, estado))"
    )
    conexao.execute("CREATE INDEX IF NOT EXISTS idx_sessoes_fim ON sessoes(fim)")
    conexao.commit()
    # `processos_nomes` guarda cada nome uma vez: medido, 15,3 bytes por linha
    # de `processos_5s` contra 33,3 com o nome em texto -- 4,0 MB/dia em vez de
    # 8,6. `processos_leituras` diz quais metricas foram MEDIDAS em cada
    # instante: sem ela, nenhuma linha de GPU nao distinguiria "ninguem usou"
    # de "a leitura falhou" (regra 1).
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS processos_nomes ("
        "id INTEGER PRIMARY KEY, nome TEXT NOT NULL UNIQUE)"
    )
    # O `UNIQUE` da coluna diferencia maiusculas; e' este indice que impede
    # `obs64` e `OBS64` de virarem dois ids quando coletor e importador do
    # SRUM (dois processos) inserem o mesmo programa ao mesmo tempo -- ver
    # `_id_do_nome`. Revisao do ramo de 18/09/2026: o banco de producao tinha
    # 82 nomes e nenhuma duplicata de caixa, entao o indice nasce sem erro.
    conexao.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_processos_nomes_nocase "
        "ON processos_nomes(nome COLLATE NOCASE)"
    )
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS processos_5s ("
        "timestamp REAL NOT NULL, metrica INTEGER NOT NULL, "
        "nome_id INTEGER NOT NULL, valor INTEGER NOT NULL, "
        "PRIMARY KEY (timestamp, metrica, nome_id)) WITHOUT ROWID"
    )
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS processos_leituras ("
        "timestamp REAL PRIMARY KEY, medidas INTEGER NOT NULL)"
    )
    # Fotos de pico (spec 2026-10-16). `cpu_sem_dono` de `processos_leituras`
    # nasce por `_migrar_colunas_novas`, igual em banco novo e antigo.
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS picos ("
        "timestamp REAL PRIMARY KEY, motivo INTEGER NOT NULL, "
        "cpu_uso INTEGER, cpu_temp INTEGER, cpu_sem_dono INTEGER)"
    )
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS picos_processos ("
        "timestamp REAL NOT NULL, posicao INTEGER NOT NULL, "
        "pid INTEGER NOT NULL, nome_id INTEGER NOT NULL, "
        "pai_nome_id INTEGER, cpu INTEGER NOT NULL, alvo TEXT, "
        "PRIMARY KEY (timestamp, posicao)) WITHOUT ROWID"
    )
    # Foco (spec 2026-09-18, tempo por programa, secao 4). Linha com
    # `nome_id NULL` = havia leitura e nada na frente; linha AUSENTE = nao
    # foi lido. "Em uso" NAO e' gravado aqui: a aba Programas cruza com os
    # intervalos `em_uso` de `sessoes`, que o RegistroUso fecha
    # retroativamente -- uma marca gravada no instante discordaria da aba
    # Sessoes nos 5 minutos antes de cada ociosidade.
    #
    # WITHOUT ROWID (revisao do ramo, 18/09/2026): uma chave REAL numa tabela
    # comum vira linha com rowid MAIS um indice separado da chave -- medido
    # em 100 mil linhas sinteticas, 36,9 bytes por linha contra 17,0. A
    # tabela ainda nao existia no banco de producao quando isto mudou.
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS foco_5s ("
        "timestamp REAL PRIMARY KEY, nome_id INTEGER) WITHOUT ROWID"
    )
    # SRUM (spec 2026-09-18, secao 4). `NULL` = aquela tabela do SRUM nao tinha
    # a hora (a linha do tempo so guarda 7 dias). Permanente: e' o que sobra
    # depois que o SRUM rola.
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS srum_horas ("
        "hora_fim REAL NOT NULL, nome_id INTEGER NOT NULL, "
        "cpu_ciclos INTEGER, bytes_enviados INTEGER, bytes_recebidos INTEGER, "
        "entrada_s INTEGER, PRIMARY KEY (hora_fim, nome_id)) WITHOUT ROWID"
    )
    conexao.execute(
        "CREATE TABLE IF NOT EXISTS srum_importacoes ("
        "inicio REAL PRIMARY KEY, fim REAL, estado TEXT NOT NULL, "
        "etapa TEXT, motivo TEXT, horas INTEGER)"
    )
    conexao.commit()
    historico_armazenamento.criar_tabelas(conexao)
    _migrar_colunas_novas(conexao)
    return conexao


def abrir_leitura(caminho=None):
    """Conexao somente leitura, sem CREATE/ALTER/PRAGMA de escrita -- para
    processos que so' consultam (o overlay). `mode=ro` faz o SQLite recusar
    qualquer escrita, entao esta conexao nunca dispara a migracao de colunas
    nem cria o arquivo se ele nao existir.

    E' a diferenca entre o overlay ser um leitor de verdade e ele arriscar
    ganhar a corrida do `ALTER TABLE` contra o coletor no mesmo logon (F1/F3):
    os dois processos sobem na mesma tarefa agendada `ONLOGON`, e se um campo
    novo entrar em `campos.CAMPOS`, `abrir()` tentaria migrar a coluna nos
    dois -- quem perdesse a corrida quebraria com `duplicate column name`. Com
    `abrir_leitura`, o overlay nunca chega perto disso.
    """
    caminho = Path(caminho) if caminho is not None else CAMINHO_PADRAO
    uri = caminho.resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def _migrar_colunas_novas(conexao):
    """Acrescenta com ALTER TABLE as colunas que faltarem em cada tabela.

    `CREATE TABLE IF NOT EXISTS` nao altera tabela existente: sem isto, um
    campo novo em `campos.CAMPOS` ficaria faltando para sempre num banco ja
    criado, e toda gravacao passaria a falhar -- em silencio, porque o coletor
    roda sem console.

    Defesa contra a corrida entre dois escritores no mesmo logon (coletor e,
    desde a terceira tarefa agendada, um overlay que tambem poderia chamar
    `abrir` -- por isso o overlay usa `abrir_leitura`, que nunca chega aqui,
    mas esta funcao continua protegendo o coletor de qualquer OUTRO processo
    escritor futuro): se outro processo ja tiver ganhado a corrida e
    adicionado a coluna primeiro, o `ALTER TABLE` deste processo levanta
    "duplicate column name" -- tolerado, porque o resultado (a coluna existe)
    e' o que se queria. Qualquer OUTRO `OperationalError` (disco cheio,
    banco corrompido, `database is locked`...) continua subindo.
    """
    for tabela, esperadas in (
        ("amostras_5s", campos.NOMES),
        ("amostras_1min", agregacao.COLUNAS),
        ("processos_leituras", ("cpu_sem_dono",)),
        ("armaz_alertas", ("avisado", "tentativas")),
    ):
        existentes = {
            linha[1] for linha in conexao.execute(f"PRAGMA table_info({tabela})")
        }
        faltando = [nome for nome in esperadas if nome not in existentes]
        for nome in faltando:
            try:
                conexao.execute(f"ALTER TABLE {tabela} ADD COLUMN {nome} INTEGER")
            except sqlite3.OperationalError as erro:
                if "duplicate column" not in str(erro).lower():
                    raise
        if faltando:
            conexao.commit()


def gravar(conexao, timestamp, amostra):
    """INSERT OR REPLACE: um retry do coletor no mesmo instante corrige a
    linha em vez de duplicar.

    As colunas sao nomeadas explicitamente (nao `VALUES (...)` posicional):
    um banco aberto antes de um campo novo ser acrescentado a `campos.CAMPOS`
    so ganha a coluna na proxima chamada de `abrir` (ver `_migrar_colunas_novas`).
    Ate isso acontecer, um INSERT posicional contando com N colunas quebraria
    contra uma tabela com N-1; nomeando as colunas o INSERT so depende de
    `abrir` ja ter rodado antes -- que e' sempre o caso, `gravar` nunca e'
    chamado sobre uma conexao que nao passou por `abrir`.
    """
    nomes_colunas = ", ".join(("timestamp",) + campos.NOMES)
    valores = [timestamp] + campos.para_linha(amostra)
    marcadores = ", ".join("?" * len(valores))
    conexao.execute(
        f"INSERT OR REPLACE INTO amostras_5s ({nomes_colunas}) VALUES ({marcadores})",
        valores,
    )
    conexao.commit()


def ler_intervalo(conexao, desde, ate):
    """Amostras em `[desde, ate]`, FECHADO nas duas pontas -- e' o que a GUI
    pede ("ate agora"). Para um lote que tem de emendar com o seguinte sem
    perder nem repetir amostra, use `ler_intervalo_semiaberto`."""
    return _ler_amostras(
        conexao, "timestamp >= ? AND timestamp <= ?", (desde, ate)
    )


def ler_intervalo_semiaberto(conexao, desde, limite):
    """Amostras em `[desde, limite)`. E' a leitura da agregacao por minuto.

    `timestamp` e' REAL (regra 10): uma amostra das 16:28:59,658 pertence ao
    minuto 16:28. O lote lia `ler_intervalo(desde, limite - 1)`, como se o
    timestamp fosse inteiro, e toda amostra em `[limite - 1, limite)` ficava
    fora -- e fora PARA SEMPRE, porque a passada seguinte comeca no minuto
    seguinte. Medido no banco real em 22/10/2026: 174 minutos de
    `amostras_1min` gravados sem a amostra do segundo 59, entre eles um pico
    de CPU de 52,0% gravado como 33,4%. Semiaberto, dois lotes vizinhos
    `[a, b)` e `[b, c)` cobrem tudo uma vez so."""
    return _ler_amostras(
        conexao, "timestamp >= ? AND timestamp < ?", (desde, limite)
    )


def _ler_amostras(conexao, condicao, parametros):
    colunas = ", ".join(campos.NOMES)
    cursor = conexao.execute(
        f"SELECT timestamp, {colunas} FROM amostras_5s "
        f"WHERE {condicao} ORDER BY timestamp ASC",
        parametros,
    )
    linhas = []
    for registro in cursor.fetchall():
        linha = {"timestamp": registro[0]}
        linha.update(campos.de_linha(registro[1:]))
        linhas.append(linha)
    return linhas


def ultima_amostra(conexao):
    """A leitura mais recente de amostras_5s, desescalada -- ou None se a
    tabela estiver vazia. Espelha `ler_intervalo`, mas uma linha so'."""
    colunas = ", ".join(campos.NOMES)
    linha = conexao.execute(
        f"SELECT timestamp, {colunas} FROM amostras_5s "
        "ORDER BY timestamp DESC LIMIT 1"
    ).fetchone()
    if linha is None:
        return None
    amostra = {"timestamp": linha[0]}
    amostra.update(campos.de_linha(linha[1:]))
    return amostra


def podar(conexao, agora, retencao_s=RETENCAO_5S_S):
    """Devolve quantas amostras de SENSORES apagou -- e' o contrato que os
    testes de `test_banco.py` conferem. As tabelas de processos e `foco_5s`
    seguem a mesma retencao; `processos_nomes` nao e' podada: e' permanente,
    e quem mais a alimenta e' o importador do SRUM, nao o coletor. Medido no
    banco real em 22/10/2026: 1.317 nomes, 1.314 deles vindos do SRUM (207
    de `processos_5s`, 67 do foco, 85 dos picos), texto medio de 25
    caracteres -- crescimento pequeno, sem motivo para poda hoje. A versao
    anterior deste comentario dizia "~100 nomes", o que valia so antes do
    SRUM."""
    corte = agora - retencao_s
    cursor = conexao.execute(
        "DELETE FROM amostras_5s WHERE timestamp < ?", (corte,)
    )
    apagadas = cursor.rowcount
    conexao.execute("DELETE FROM processos_5s WHERE timestamp < ?", (corte,))
    conexao.execute(
        "DELETE FROM processos_leituras WHERE timestamp < ?", (corte,)
    )
    conexao.execute("DELETE FROM foco_5s WHERE timestamp < ?", (corte,))
    corte_picos = agora - RETENCAO_PICOS_S
    conexao.execute("DELETE FROM picos WHERE timestamp < ?", (corte_picos,))
    conexao.execute(
        "DELETE FROM picos_processos WHERE timestamp < ?", (corte_picos,)
    )
    conexao.commit()
    return apagadas


def _fator_da_coluna(coluna):
    """`cpu_temp_media` e `cpu_temp_pico` usam o fator de `cpu_temp`."""
    nome = coluna.rsplit("_", 1)[0]
    return campos.FATORES[nome]


def gravar_minuto(conexao, minuto, resumo):
    """INSERT OR REPLACE: regravar o mesmo minuto corrige em vez de duplicar.

    A tabela `amostras_1min` e' permanente -- nunca passa por `podar`. E' ela
    que sustenta consultas de longo prazo ("como estava marco") depois que o
    bruto de 5 s da mesma janela ja foi descartado pela retencao rolante.
    """
    nomes = ", ".join(("minuto",) + agregacao.COLUNAS)
    valores = [int(minuto)] + [
        campos.escalar(resumo.get(coluna), _fator_da_coluna(coluna))
        for coluna in agregacao.COLUNAS
    ]
    marcadores = ", ".join("?" * len(valores))
    conexao.execute(
        f"INSERT OR REPLACE INTO amostras_1min ({nomes}) VALUES ({marcadores})",
        valores,
    )
    conexao.commit()


def ler_minutos(conexao, desde, ate):
    nomes = ", ".join(agregacao.COLUNAS)
    cursor = conexao.execute(
        f"SELECT minuto, {nomes} FROM amostras_1min "
        "WHERE minuto >= ? AND minuto <= ? ORDER BY minuto ASC",
        (int(desde), int(ate)),
    )
    linhas = []
    for registro in cursor.fetchall():
        linha = {"minuto": registro[0]}
        for coluna, valor in zip(agregacao.COLUNAS, registro[1:]):
            linha[coluna] = campos.desescalar(valor, _fator_da_coluna(coluna))
        linhas.append(linha)
    return linhas


COLUNAS_PICO_HISTORICO = ("cpu_uso_pico", "cpu_temp_pico", "gpu_uso_pico", "gpu_temp_pico")


def ler_minutos_picos(conexao, desde, ate):
    """`ler_minutos` so' com `minuto` e as quatro colunas de pico que a aba
    Historico desenha -- mesmo trecho fechado `[desde, ate]`, mesma ordem,
    mesmos valores.

    Task 8 das correcoes da auditoria (3-gui I4): a leitura completa
    desescalava as 36 colunas, com `_fator_da_coluna` (e o `rsplit` dele)
    chamado 2,3 milhoes de vezes em 30 dias -- 85% do tempo da carga, para
    colunas que ninguem desenha. Aqui o fator sai uma vez por coluna, fora
    do laco, e a conta e' a de `campos.desescalar`: `None` continua `None`,
    zero continua zero."""
    c1, c2, c3, c4 = COLUNAS_PICO_HISTORICO
    f1, f2, f3, f4 = (_fator_da_coluna(coluna) for coluna in COLUNAS_PICO_HISTORICO)
    cursor = conexao.execute(
        f"SELECT minuto, {c1}, {c2}, {c3}, {c4} FROM amostras_1min "
        "WHERE minuto >= ? AND minuto <= ? ORDER BY minuto ASC",
        (int(desde), int(ate)),
    )
    return [
        {
            "minuto": minuto,
            c1: None if v1 is None else v1 / f1,
            c2: None if v2 is None else v2 / f2,
            c3: None if v3 is None else v3 / f3,
            c4: None if v4 is None else v4 / f4,
        }
        for minuto, v1, v2, v3, v4 in cursor.fetchall()
    ]


def ultimo_minuto_resumido(conexao):
    achado = conexao.execute("SELECT MAX(minuto) FROM amostras_1min").fetchone()[0]
    return achado


def primeiro_instante_bruto(conexao, piso=None):
    """Menor `timestamp` bruto a partir de `piso`, ou None se nao ha nenhum.

    E' a ancora da agregacao. `ultimo_minuto_resumido + 60` NAO serve: num
    vao maior que o teto do lote, a janela cai inteira dentro do vao, nada e'
    lido, o ultimo minuto nao avanca, e a agregacao trava para sempre.
    """
    if piso is None:
        return conexao.execute(
            "SELECT MIN(timestamp) FROM amostras_5s"
        ).fetchone()[0]
    return conexao.execute(
        "SELECT MIN(timestamp) FROM amostras_5s WHERE timestamp >= ?", (piso,)
    ).fetchone()[0]


def gravar_intervalo(conexao, intervalo):
    """Chave `(inicio, estado)`: o backfill roda a cada logon e reescreve os
    mesmos intervalos. Sem isso, cada logon duplicaria o historico inteiro."""
    conexao.execute(
        "INSERT OR REPLACE INTO sessoes "
        "(inicio, fim, estado, origem, motivo_fim) VALUES (?, ?, ?, ?, ?)",
        (
            float(intervalo["inicio"]),
            float(intervalo["fim"]),
            intervalo["estado"],
            intervalo["origem"],
            intervalo.get("motivo_fim"),
        ),
    )
    conexao.commit()


def ler_sessoes(conexao, desde, ate):
    """Traz tambem os intervalos que CRUZAM a janela: uma sessao que comecou
    ontem e terminou hoje conta para hoje."""
    cursor = conexao.execute(
        "SELECT inicio, fim, estado, origem, motivo_fim FROM sessoes "
        "WHERE fim >= ? AND inicio <= ? ORDER BY inicio ASC",
        (float(desde), float(ate)),
    )
    return [
        {"inicio": linha[0], "fim": linha[1], "estado": linha[2],
         "origem": linha[3], "motivo_fim": linha[4]}
        for linha in cursor.fetchall()
    ]


def ultimo_evento_importado(conexao):
    """`MAX(fim)` SO das linhas do Event Log.

    Sem o filtro por origem, a linha aberta do registro de uso -- reescrita a
    cada 5 s com `fim = agora` -- faz esta funcao devolver sempre "agora".
    Medido no banco de producao: `MAX(fim)` de todos deu 06/09 10:47, e so de
    `event_log`, 09:49.

    Ela e' a ancora de recuo quando nao ha sessao aberta, ou seja, exatamente
    quando a PRIMEIRA importacao falhou. Com "agora" no lugar do ultimo evento
    de verdade, a tentativa seguinte pediria ao Event Log pouco mais de um dia
    em vez dos 19 que o log guarda; nada voltaria, nenhuma sessao `ligado`
    seria aberta, e a hora seguinte repetiria o mesmo. O log rola e nada
    recupera os 19 dias.
    """
    return conexao.execute(
        "SELECT MAX(fim) FROM sessoes WHERE origem = ?",
        (sessoes.ORIGEM_EVENT_LOG,),
    ).fetchone()[0]


def inicio_sessao_aberta(conexao):
    """`inicio` da sessao em curso, ou `None` se nao ha nenhuma.

    E' a ancora da releitura do Event Log. `MAX(fim)` NAO serve: enquanto a
    sessao esta aberta, o `fim` dela e' provisorio (o `agora` da ultima
    importacao) e anda junto com o coletor. Numa sessao de mais de um dia --
    10 das 22 desta maquina, a maior com 87,8 h -- a janela ancorada nele cai
    depois do boot, `derivar` nunca reabre a sessao, e o desligamento que
    vier depois e' descartado como orfao. O `inicio` e' o proprio boot: nao
    se move.

    So `ligado`: um `suspenso` tambem tem `motivo_fim` nulo, e ancorar nele
    pularia para dentro da sessao, perdendo o boot do mesmo jeito.
    """
    linha = conexao.execute(
        "SELECT MIN(inicio) FROM sessoes "
        "WHERE estado = 'ligado' AND motivo_fim IS NULL"
    ).fetchone()
    return linha[0]


def ultimo_sinal_de_vida(conexao, depois_de, antes_de):
    """O instante mais tarde em `(depois_de, antes_de]` em que a maquina
    comprovadamente estava de pe, ou `None` sem nenhum (spec 2026-10-23,
    §3a.1). E' o fim da sessao que caiu: `depois_de` e' o boot que a abriu,
    `antes_de` o boot que a encontrou aberta.

    Duas fontes, o maior das duas: a ultima amostra de `amostras_5s` e o
    `fim` dos intervalos do COLETOR (`em_uso`/`ocioso`/`ligado`). Nunca os do
    Event Log: a propria sessao `ligado` vai ate o boot, e conta-la faria
    toda queda terminar no boot de novo.

    Borda de baixo aberta (no proprio boot nao e' sinal de que a sessao
    durou), de cima fechada. Um intervalo do coletor que termine DEPOIS de
    `antes_de` fica de fora inteiro -- o fim dele nao e' um instante desta
    sessao.

    Estavel enquanto o carimbo do boot estiver certo: o que esta antes de
    `antes_de` nao muda mais depois do boot (o coletor so grava o presente),
    entao reimportar a mesma queda de hora em hora devolve o mesmo valor. Um
    relogio errado no boot (antes de o Windows sincronizar com o NTP; ver a
    armadilha da leitura reversa do Event Log) desloca a janela: o resultado
    pode mudar se o carimbo do boot mudar, mas nunca passa de `antes_de` --
    nunca depois do boot que a fecha.
    """
    amostra = conexao.execute(
        "SELECT MAX(timestamp) FROM amostras_5s WHERE timestamp > ? AND timestamp <= ?",
        (float(depois_de), float(antes_de)),
    ).fetchone()[0]
    intervalo = conexao.execute(
        "SELECT MAX(fim) FROM sessoes WHERE origem = ? AND fim > ? AND fim <= ?",
        (sessoes.ORIGEM_COLETOR, float(depois_de), float(antes_de)),
    ).fetchone()[0]
    achados = [v for v in (amostra, intervalo) if v is not None]
    return max(achados) if achados else None


def _id_do_nome(conexao, nome):
    """Id do nome, SEM diferenciar maiusculas (spec 2026-09-18, secao 4).

    O SRUM grava caminhos em minusculas (`programa exemplo.exe`) e o
    coletor grava `Programa Exemplo`; com busca exata o mesmo programa
    viraria dois. Um nome novo entra com a grafia de quem o viu primeiro.
    `COLLATE NOCASE` so dobra ASCII -- nomes de executavel desta maquina sao
    ASCII, e um nome acentuado com caixa diferente continuaria separado.

    INSERT OR IGNORE primeiro, SELECT depois -- e nao o contrario. Coletor e
    importador do SRUM sao DOIS PROCESSOS no mesmo banco: com SELECT-e-depois-
    INSERT, o SELECT do coletor nao ve o nome que o importador acabou de
    inserir sem commit (WAL), o INSERT espera a trava e, quando ela sai, ou
    bate no `UNIQUE` (mesma grafia: IntegrityError, amostra perdida) ou cria
    um segundo id (outra caixa). Com o INSERT primeiro, a espera acontece
    ANTES da leitura, o indice `idx_processos_nomes_nocase` faz o IGNORE
    valer para qualquer caixa, e o SELECT ja ve o nome do outro processo.
    """
    conexao.execute(
        "INSERT OR IGNORE INTO processos_nomes (nome) VALUES (?)", (nome,)
    )
    return conexao.execute(
        "SELECT id FROM processos_nomes WHERE nome = ? COLLATE NOCASE "
        "ORDER BY id LIMIT 1",
        (nome,),
    ).fetchone()[0]


def gravar_processos(conexao, timestamp, leitura, cpu_sem_dono=None):
    """Grava uma leitura de `LeitorProcessos.ler` numa transacao so.

    `cpu_sem_dono` (percentual, ou `None` se nao medido) vai na mesma linha de
    `processos_leituras` e na mesma transacao; `0.0` grava `0`, `None` grava
    `NULL` (regra 1).

    Metrica `None` -> bit APAGADO e nenhuma linha: nao se sabe. Metrica `[]` ->
    bit ACESO e nenhuma linha: medido, ninguem acima de zero. Item cujo
    inteiro escalado dê `0` tambem nao vira linha (emenda de 16/09/2026): o
    bit da metrica continua aceso, mas a regra numero um -- algo medido acima
    de zero nunca pode ser gravado como zero -- proibe a linha.

    Laco de `execute`, nao `executemany`: o projeto tem dubles de conexao que
    embrulham so `execute` e `commit`, e sao 15 linhas por amostra.
    """
    instante = float(timestamp)
    medidas = 0
    try:
        for metrica, codigo in METRICAS_PROCESSOS.items():
            itens = leitura.get(metrica)
            if itens is None:
                continue
            medidas |= BITS_PROCESSOS[metrica]
            for nome, valor in itens:
                escalado = campos.escalar(valor, FATORES_PROCESSOS[metrica])
                if escalado == 0:
                    continue
                conexao.execute(
                    "INSERT OR REPLACE INTO processos_5s "
                    "(timestamp, metrica, nome_id, valor) VALUES (?, ?, ?, ?)",
                    (instante, codigo, _id_do_nome(conexao, nome), escalado),
                )
        conexao.execute(
            "INSERT OR REPLACE INTO processos_leituras "
            "(timestamp, medidas, cpu_sem_dono) VALUES (?, ?, ?)",
            (instante, medidas,
             campos.escalar(cpu_sem_dono, FATOR_CPU_SEM_DONO)),
        )
    except Exception:
        # Emenda de 16/09/2026: sem isto, linhas ja inseridas de um item
        # anterior no mesmo laco ficariam soltas ate o commit da proxima
        # amostra de SENSORES -- sobrevivendo a uma gravacao de processos que
        # o chamador acredita ter falhado por inteiro.
        #
        # Se o proprio rollback falhar, a excecao dele nao pode tomar o lugar
        # da causa original no log: um "disco cheio" apareceria como "banco
        # fechado", e o diagnostico iria para o lugar errado.
        try:
            conexao.rollback()
        except Exception:
            pass
        raise
    conexao.commit()


def ler_processos(conexao, desde, ate):
    """`{timestamp: {"cpu": ..., "memoria": ..., "gpu": ...}}`.

    `None` onde o bit estava apagado, `[]` onde estava aceso sem linhas. Cada
    lista na ordem de `ordenar_top` -- maior primeiro, empate por nome -- com os
    valores ja desescalados. Instante sem linha em `processos_leituras` nao
    aparece: processos nao foram lidos ali.
    """
    metrica_do_codigo = {
        codigo: metrica for metrica, codigo in METRICAS_PROCESSOS.items()
    }
    leituras = {}
    for instante, medidas in conexao.execute(
        "SELECT timestamp, medidas FROM processos_leituras "
        "WHERE timestamp BETWEEN ? AND ? ORDER BY timestamp",
        (float(desde), float(ate)),
    ):
        leituras[instante] = {
            metrica: ([] if (medidas & bit) != 0 else None)
            for metrica, bit in BITS_PROCESSOS.items()
        }
    for instante, codigo, nome, valor in conexao.execute(
        "SELECT p.timestamp, p.metrica, n.nome, p.valor FROM processos_5s p "
        "JOIN processos_nomes n ON n.id = p.nome_id "
        "WHERE p.timestamp BETWEEN ? AND ?",
        (float(desde), float(ate)),
    ):
        metrica = metrica_do_codigo.get(codigo)
        leitura = leituras.get(instante)
        if metrica is None or leitura is None or leitura[metrica] is None:
            continue
        leitura[metrica].append(
            (nome, campos.desescalar(valor, FATORES_PROCESSOS[metrica]))
        )
    for leitura in leituras.values():
        for itens in leitura.values():
            if itens is not None:
                itens.sort(key=lambda par: (-par[1], par[0]))
    return leituras


def gravar_pico(conexao, timestamp, pico):
    """Grava a foto de um pico (`picos` + `picos_processos`) numa transacao so.

    Regravar o mesmo `timestamp` substitui o conjunto inteiro (as linhas de
    processos antigas saem). Qualquer falha desfaz tudo, inclusive a foto
    anterior daquele instante, e a excecao original e' a que sobe.
    """
    instante = float(timestamp)
    try:
        conexao.execute("DELETE FROM picos_processos WHERE timestamp = ?",
                        (instante,))
        conexao.execute(
            "INSERT OR REPLACE INTO picos "
            "(timestamp, motivo, cpu_uso, cpu_temp, cpu_sem_dono) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                instante,
                pico["motivo"],
                campos.escalar(pico["cpu_uso"], campos.FATORES["cpu_uso"]),
                campos.escalar(pico["cpu_temp"], campos.FATORES["cpu_temp"]),
                campos.escalar(pico["cpu_sem_dono"], FATOR_CPU_SEM_DONO),
            ),
        )
        for posicao, processo in enumerate(pico["processos"]):
            pai = processo["pai"]
            conexao.execute(
                "INSERT INTO picos_processos "
                "(timestamp, posicao, pid, nome_id, pai_nome_id, cpu, alvo) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    instante,
                    posicao,
                    processo["pid"],
                    _id_do_nome(conexao, processo["nome"]),
                    None if pai is None else _id_do_nome(conexao, pai),
                    campos.escalar(processo["cpu"], FATOR_CPU_FOTO),
                    processo["alvo"],
                ),
            )
    except Exception:
        # Mesmo cuidado de `gravar_processos`: a causa original nao pode ser
        # trocada pela excecao de um rollback que tambem falhou.
        try:
            conexao.rollback()
        except Exception:
            pass
        raise
    conexao.commit()


def ler_picos(conexao, desde, ate):
    """Fotos de pico em `[desde, ate]`, em ordem crescente, na forma de
    `gravar_pico` mais `"timestamp"`; processos na ordem de `posicao`."""
    picos = []
    por_instante = {}
    for instante, motivo, uso, temp, sem_dono in conexao.execute(
        "SELECT timestamp, motivo, cpu_uso, cpu_temp, cpu_sem_dono FROM picos "
        "WHERE timestamp BETWEEN ? AND ? ORDER BY timestamp",
        (float(desde), float(ate)),
    ):
        pico = {
            "timestamp": instante,
            "motivo": motivo,
            "cpu_uso": campos.desescalar(uso, campos.FATORES["cpu_uso"]),
            "cpu_temp": campos.desescalar(temp, campos.FATORES["cpu_temp"]),
            "cpu_sem_dono": campos.desescalar(sem_dono, FATOR_CPU_SEM_DONO),
            "processos": [],
        }
        picos.append(pico)
        por_instante[instante] = pico
    for instante, pid, nome, pai, cpu, alvo in conexao.execute(
        "SELECT p.timestamp, p.pid, n.nome, pn.nome, p.cpu, p.alvo "
        "FROM picos_processos p "
        "JOIN processos_nomes n ON n.id = p.nome_id "
        "LEFT JOIN processos_nomes pn ON pn.id = p.pai_nome_id "
        "WHERE p.timestamp BETWEEN ? AND ? ORDER BY p.timestamp, p.posicao",
        (float(desde), float(ate)),
    ):
        pico = por_instante.get(instante)
        if pico is None:
            continue
        pico["processos"].append({
            "nome": nome,
            "pid": pid,
            "pai": pai,
            "cpu": campos.desescalar(cpu, FATOR_CPU_FOTO),
            "alvo": alvo,
        })
    return picos


def resumir_processos(conexao, desde, ate, n):
    """Quem consumiu no trecho SEMIABERTO `[desde, ate)`, pela media.

    `leituras` e' quantas linhas de `processos_leituras` caem no trecho. Cada
    metrica e' `None` se nenhuma leitura do trecho a mediu (bit apagado em
    todas), `[]` se foi medida e ninguem passou de zero, ou a lista
    `[(nome, media)]` do maior para o menor, empate por nome, cortada em `n`.

    A media divide pelas leituras que MEDIRAM aquela metrica, nao pelo total:
    uma leitura com a CPU nao medida nao pode puxar a media para baixo. E ela
    e' um PISO -- o coletor guarda so o top 5 de cada leitura, entao quem
    ficou de fora de uma leitura contribui zero nela.
    """
    inicio, fim = float(desde), float(ate)
    medidas_por_metrica = {metrica: 0 for metrica in METRICAS_PROCESSOS}
    leituras = 0
    for (medidas,) in conexao.execute(
        "SELECT medidas FROM processos_leituras "
        "WHERE timestamp >= ? AND timestamp < ?",
        (inicio, fim),
    ):
        leituras += 1
        for metrica, bit in BITS_PROCESSOS.items():
            if (medidas & bit) != 0:
                medidas_por_metrica[metrica] += 1
    somas = {metrica: {} for metrica in METRICAS_PROCESSOS}
    metrica_do_codigo = {
        codigo: metrica for metrica, codigo in METRICAS_PROCESSOS.items()
    }
    for codigo, nome, soma in conexao.execute(
        "SELECT p.metrica, n.nome, SUM(p.valor) FROM processos_5s p "
        "JOIN processos_nomes n ON n.id = p.nome_id "
        "WHERE p.timestamp >= ? AND p.timestamp < ? "
        "GROUP BY p.metrica, p.nome_id",
        (inicio, fim),
    ):
        metrica = metrica_do_codigo.get(codigo)
        if metrica is not None:
            somas[metrica][nome] = soma
    resumo = {"leituras": leituras}
    for metrica in METRICAS_PROCESSOS:
        quantas = medidas_por_metrica[metrica]
        if quantas == 0:
            resumo[metrica] = None
            continue
        medias = [
            (nome, campos.desescalar(soma, FATORES_PROCESSOS[metrica]) / quantas)
            for nome, soma in somas[metrica].items()
        ]
        medias.sort(key=lambda par: (-par[1], par[0]))
        resumo[metrica] = medias[:n]
    return resumo


def gravar_foco(conexao, timestamp, nome):
    """O programa na frente no instante da amostra. `nome` `None` = havia
    leitura e nada na frente (tela bloqueada, area de trabalho, processo que
    nao deixou ler o nome): grava `nome_id NULL`. Quem nao leu nao chama."""
    try:
        nome_id = None if nome is None else _id_do_nome(conexao, nome)
        conexao.execute(
            "INSERT OR REPLACE INTO foco_5s (timestamp, nome_id) VALUES (?, ?)",
            (float(timestamp), nome_id),
        )
    except Exception:
        # O rollback embrulhado: se ele tambem falhar, a causa original
        # continua sendo a que sobe (armadilha paga em 18/09/2026).
        try:
            conexao.rollback()
        except Exception:
            pass
        raise
    conexao.commit()


def ler_foco(conexao, desde, ate):
    """`[(timestamp, nome ou None)]` no trecho SEMIABERTO `[desde, ate)`."""
    return [
        (instante, nome)
        for instante, nome in conexao.execute(
            "SELECT f.timestamp, n.nome FROM foco_5s f "
            "LEFT JOIN processos_nomes n ON n.id = f.nome_id "
            "WHERE f.timestamp >= ? AND f.timestamp < ? ORDER BY f.timestamp",
            (float(desde), float(ate)),
        )
    ]


def primeiro_foco(conexao):
    return conexao.execute("SELECT MIN(timestamp) FROM foco_5s").fetchone()[0]


COLUNAS_SRUM = ("cpu_ciclos", "bytes_enviados", "bytes_recebidos", "entrada_s")


def gravar_srum_horas(conexao, horas):
    """`{(hora_fim, nome): {coluna: int ou None}}` numa transacao so.

    Upsert que so atualiza as colunas que vieram COM valor. `INSERT OR
    REPLACE` (o que o spec dizia) apagaria dado: depois de 7 dias o SRUM ja
    nao tem `UserInputS` de uma hora antiga, e a importacao seguinte regravaria
    a hora com `entrada_s = NULL` por cima do valor bom.
    """
    atualizacoes = ", ".join(
        f"{coluna} = COALESCE(excluded.{coluna}, srum_horas.{coluna})"
        for coluna in COLUNAS_SRUM
    )
    try:
        # Cada nome resolvido UMA vez, antes dos upserts (revisao do ramo,
        # 18/09/2026): resolver linha a linha repetia duas consultas por
        # chave -- 47 mil chaves para poucas centenas de nomes no SRUM real
        # -- e a trava de escrita, que o coletor espera, durava segundos.
        # Continua a mesma transacao: uma falha em qualquer ponto desfaz os
        # nomes novos junto com as horas.
        ids = {}
        for _hora_fim, nome in horas:
            if nome not in ids:
                ids[nome] = _id_do_nome(conexao, nome)
        for (hora_fim, nome), valores in horas.items():
            conexao.execute(
                "INSERT INTO srum_horas (hora_fim, nome_id, "
                + ", ".join(COLUNAS_SRUM)
                + ") VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (hora_fim, nome_id) DO UPDATE SET " + atualizacoes,
                (float(hora_fim), ids[nome])
                + tuple(valores[coluna] for coluna in COLUNAS_SRUM),
            )
    except Exception:
        try:
            conexao.rollback()
        except Exception:
            pass
        raise
    conexao.commit()
    return len(horas)


def ler_srum_horas(conexao, desde, ate):
    """Linhas com `hora_fim` no trecho SEMIABERTO `[desde, ate)`."""
    return [
        dict(zip(("hora_fim", "nome") + COLUNAS_SRUM, registro))
        for registro in conexao.execute(
            "SELECT s.hora_fim, n.nome, s."
            + ", s.".join(COLUNAS_SRUM)
            + " FROM srum_horas s JOIN processos_nomes n ON n.id = s.nome_id "
            "WHERE s.hora_fim >= ? AND s.hora_fim < ? ORDER BY s.hora_fim, n.nome",
            (float(desde), float(ate)),
        )
    ]


def iniciar_importacao_srum(conexao, inicio):
    conexao.execute(
        "INSERT OR REPLACE INTO srum_importacoes (inicio, estado) "
        "VALUES (?, 'rodando')",
        (float(inicio),),
    )
    conexao.commit()


def concluir_importacao_srum(conexao, inicio, fim, estado, etapa=None,
                             motivo=None, horas=None):
    conexao.execute(
        "UPDATE srum_importacoes SET fim = ?, estado = ?, etapa = ?, "
        "motivo = ?, horas = ? WHERE inicio = ?",
        (float(fim), estado, etapa, motivo, horas, float(inicio)),
    )
    conexao.commit()


def ultima_importacao_srum(conexao):
    registro = conexao.execute(
        "SELECT inicio, fim, estado, etapa, motivo, horas "
        "FROM srum_importacoes ORDER BY inicio DESC LIMIT 1"
    ).fetchone()
    if registro is None:
        return None
    return dict(zip(("inicio", "fim", "estado", "etapa", "motivo", "horas"), registro))
