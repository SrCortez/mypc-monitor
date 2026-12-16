"""Registro das tarefas agendadas e diagnostico.

Tarefa agendada, nao pasta Inicializar: o LHM precisa de administrador para
ler a maior parte dos sensores, e um atalho comum faria o UAC perguntar a
cada boot -- na pratica o usuario acaba desligando o recurso. `/RL HIGHEST`
sobe elevado e em silencio.
"""

import subprocess
import sys
from pathlib import Path

from mypc_monitor import banco, congelado, lhm as lhm_mod, log as log_coletor, sensores

NOME_TAREFA_COLETOR = "MyPC Monitor - Coletor"
NOME_TAREFA_LHM = "MyPC Monitor - LibreHardwareMonitor"
NOME_TAREFA_OVERLAY = "MyPC Monitor - Overlay"
NOMES_TAREFAS = (NOME_TAREFA_COLETOR, NOME_TAREFA_LHM, NOME_TAREFA_OVERLAY)
# Tarefas com o gatilho de repeticao a cada 5 min (ver
# `comando_gatilho_de_repeticao`). O overlay fica de fora: o dono pode
# fecha-lo de proposito.
TAREFAS_COM_REPETICAO = (NOME_TAREFA_COLETOR, NOME_TAREFA_LHM)

IDADE_MAXIMA_AMOSTRA_S = 60

# Uma importacao por dia; dois dias sem uma boa e' defeito.
IDADE_MAXIMA_SRUM_S = 2 * 86400


def item_srum(ultima, agora):
    import time as _time

    from mypc_monitor import importar_srum

    nome = "Importação do SRUM"
    if ultima is None:
        return (nome, False, "nunca rodou")
    quando = _time.strftime("%d/%m %H:%M", _time.localtime(ultima["inicio"]))
    if ultima["estado"] == "quarentena":
        return (nome, False, f"quarentena desde {quando} ({ultima['etapa']}) -- {ultima['motivo']}")
    if ultima["estado"] == "rodando":
        if agora - ultima["inicio"] >= importar_srum.IMPORTACAO_MORTA_S:
            return (nome, False, f"parada em 'rodando' desde {quando} -- o processo morreu sem concluir")
        return (nome, True, f"rodando desde {quando}")
    return (nome, agora - ultima["inicio"] <= IDADE_MAXIMA_SRUM_S,
            f"ok em {quando} · {ultima['horas']} horas")


_PASTAS_PADRAO = (
    # Local real da instalacao nesta maquina (05/09/2026): instalada por
    # usuario, sem elevacao. Vem primeiro de proposito.
    Path.home() / "AppData" / "Local" / "Programs",
    Path(r"C:\Program Files"),
    Path(r"C:\Program Files (x86)"),
    Path.home() / "Desktop",
    Path.home() / "Downloads",
)


def comando_registrar_tarefa(nome, executavel, argumentos):
    alvo = f'"{executavel}"'
    if argumentos:
        alvo = f'{alvo} {argumentos}'
    return [
        "schtasks", "/Create", "/F",
        "/TN", nome,
        "/TR", alvo,
        "/SC", "ONLOGON",
        "/RL", "HIGHEST",
    ]


def comando_sem_limite_de_tempo(nome):
    """PowerShell que zera o `ExecutionTimeLimit` de uma tarefa ja criada.

    `schtasks /Create` nao tem opcao para isso, e sem o elemento no XML o
    Agendador aplica o padrao de 72 h: medido nesta maquina em 19/09/2026,
    as duas tarefas estavam com `PT72H` e o coletor 24/7 seria parado depois
    de tres dias de um mesmo logon. Nunca aconteceu -- a maior sessao continua
    no banco tem 36 h -- mas e' so' questao de tempo. `PT0S` e' "sem limite".

    So altera o campo do limite: pega as configuracoes que a tarefa ja tem
    (bateria, instancias multiplas...) e devolve-as com uma coisa mudada.
    """
    script = (
        f"$s = (Get-ScheduledTask -TaskName '{nome}').Settings; "
        "$s.ExecutionTimeLimit = 'PT0S'; "
        f"Set-ScheduledTask -TaskName '{nome}' -Settings $s | Out-Null"
    )
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]


def _ps(texto):
    """Literal de PowerShell entre aspas simples (aspa simples dobrada)."""
    return "'" + str(texto).replace("'", "''") + "'"


def comando_reinicio_e_bateria(nome):
    """PowerShell que liga o reinicio automatico e tira as travas de bateria.

    `RestartCount`/`RestartInterval` ("se a tarefa falhar, reiniciar a cada
    1 min, ate 3 vezes"). NAO PROVADO o que conta como "falhar" para o
    Agendador: em geral e' a tarefa nao conseguir INICIAR (executavel
    ausente, disco fora, conta), nao o programa terminar depois com codigo
    != 0. Nao tratar isto como protecao contra queda do coletor -- quem cobre
    a morte do processo e' o gatilho de repeticao (`comando_gatilho_de_repeticao`).
    Fica como rede a mais, barata. `StartWhenAvailable` roda um disparo
    perdido assim que possivel. As duas travas de bateria vem `true` por
    padrao e parariam o coletor se um nobreak se apresentasse ao Windows
    como bateria (M7).

    Mesmo padrao do `comando_sem_limite_de_tempo`: pega as configuracoes que
    a tarefa ja tem, muda so' estes campos e devolve.
    """
    script = (
        f"$s = (Get-ScheduledTask -TaskName {_ps(nome)}).Settings; "
        "$s.RestartCount = 3; "
        "$s.RestartInterval = 'PT1M'; "
        "$s.StartWhenAvailable = $true; "
        "$s.DisallowStartIfOnBatteries = $false; "
        "$s.StopIfGoingOnBatteries = $false; "
        f"Set-ScheduledTask -TaskName {_ps(nome)} -Settings $s | Out-Null"
    )
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]


def comando_gatilho_de_repeticao(nome):
    """PowerShell que soma um gatilho "a cada 5 min" ao gatilho de logon.

    E' a protecao de verdade contra a morte do processo (violacao de acesso
    numa extensao C, `taskkill`, OOM): sem ela so' o PROXIMO LOGON traria o
    coletor de volta, e a maquina fica ligada 24 h (auditoria de 22/10/2026,
    I1). Em ate 5 min a tarefa e' disparada de novo. `MultipleInstances =
    IgnoreNew` (que ja e' o padrao, fixado aqui de proposito) faz o disparo
    ser ignorado enquanto a instancia da tarefa esta viva; a trava de
    instancia unica do proprio coletor cobre um `coletar` rodado a mao.

    Vale para o coletor e para o LHM (o processo do LHM E' a instancia da
    tarefa: vivo, o disparo e' ignorado; morto, volta em ate 5 min). Nao para
    o overlay: o dono pode fecha-lo de proposito pela bandeja.

    Mantem os gatilhos que nao sao de horario (o de logon) e troca um gatilho
    de horario antigo, se houver: rodar o setup duas vezes nao empilha
    gatilhos. Sem `-RepetitionDuration` a repeticao e' indefinida (conferido
    nesta maquina em 23/10/2026: `Repetition.Duration` vazio).
    """
    script = (
        f"$t = Get-ScheduledTask -TaskName {_ps(nome)}; "
        "$s = $t.Settings; "
        "$s.MultipleInstances = 'IgnoreNew'; "
        "$r = New-ScheduledTaskTrigger -Once -At (Get-Date) "
        "-RepetitionInterval (New-TimeSpan -Minutes 5); "
        "$g = @($t.Triggers | Where-Object "
        "{ $_.CimClass.CimClassName -ne 'MSFT_TaskTimeTrigger' }) + $r; "
        f"Set-ScheduledTask -TaskName {_ps(nome)} -Trigger $g -Settings $s | Out-Null"
    )
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]


def elevado():
    """True se o processo atual roda como administrador.

    `schtasks /RL HIGHEST` exige um console JA elevado -- sem isso ele falha
    e, sem esta checagem, o unico sinal pro usuario seria `[FALHOU]` cru, sem
    dizer o que fazer. `ctypes.windll` so existe no Windows; qualquer erro
    aqui (plataforma errada, API indisponivel) e' tratado como "nao elevado"
    -- o pior caso e' pedir para abrir como administrador sem precisar,
    nunca o oposto.
    """
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _executavel_sem_console(executavel_python):
    """Troca `python.exe` por `pythonw.exe` na mesma pasta.

    A tarefa roda `/SC ONLOGON`: com `python.exe` (o que `sys.executable`
    aponta dentro de um processo de console) o usuario ganha uma janela de
    console preta a cada logon, para sempre. Se `pythonw.exe` nao existir do
    lado -- instalacao atipica -- cai no executavel original em vez de
    quebrar, mas avisa: silenciosamente aceitar o console de volta seria o
    tipo de regressao que ninguem nota até reclamar meses depois.

    Devolve (executavel_a_usar, aviso_ou_none).
    """
    caminho = Path(executavel_python)
    candidato = caminho.with_name("pythonw.exe")
    try:
        existe = candidato.is_file()
    except Exception:
        existe = False
    if existe:
        return str(candidato), None
    return executavel_python, (
        f"pythonw.exe nao encontrado ao lado de {executavel_python} -- "
        "usando o executavel original (vai abrir uma janela de console a cada logon)"
    )


def achar_lhm(pastas=None):
    """Procura em caminhos candidatos FIXOS, nunca com rglob.

    Um rglob em C:\\Program Files varre dezenas de milhares de arquivos e leva
    segundos -- inaceitavel num `diagnostico` que se quer instantaneo, e pior
    ainda dentro da suite de testes.
    """
    pastas = pastas if pastas is not None else _PASTAS_PADRAO
    if congelado.ativo():
        # O instalador traz o LHM ao lado do `.exe`: esse vem primeiro.
        pastas = (congelado.pasta_do_programa(), *pastas)
    for pasta in pastas:
        pasta = Path(pasta)
        candidatos = (
            pasta / "LibreHardwareMonitor" / "LibreHardwareMonitor.exe",
            pasta / "LibreHardwareMonitor.exe",
        )
        for candidato in candidatos:
            try:
                if candidato.is_file():
                    return candidato
            except Exception:
                continue
    return None


def _registrar_tarefa(executar, nome, executavel, argumentos, repetir=False):
    """Cria a tarefa e, so' se ela foi criada, ajusta as configuracoes: tira o
    limite de 72 h, liga o reinicio automatico e (so' com `repetir`) soma o
    gatilho de repeticao.

    Uma linha de resultado por ajuste, cada uma com o seu nome: se so' um
    ajuste falhar a tarefa EXISTE, e uma unica linha "falhou" mandaria o
    usuario recriar o que ja esta la. `Set-ScheduledTask` numa tarefa
    inexistente tambem falharia, entao nada e' tentado quando a criacao
    falhou.
    """
    ok, detalhe = executar(comando_registrar_tarefa(nome, executavel, argumentos))
    linhas = [(nome, ok, detalhe)]
    if not ok:
        return linhas
    ajustes = [
        (f"{nome} (limite de tempo)", comando_sem_limite_de_tempo(nome), "sem limite"),
        (f"{nome} (reinício automático)", comando_reinicio_e_bateria(nome),
         "ate 3 novas tentativas, 1 min entre elas, se a tarefa falhar (provavelmente "
         "so' falha ao iniciar; nao cobre queda do processo); roda mesmo na bateria"),
    ]
    if repetir:
        ajustes.append((f"{nome} (repetição a cada 5 min)", comando_gatilho_de_repeticao(nome),
                        "dispara de novo em ate 5 min se o processo tiver morrido"))
    for rotulo, comando, sucesso in ajustes:
        ok_ajuste, detalhe_ajuste = executar(comando)
        linhas.append((rotulo, ok_ajuste, sucesso if ok_ajuste else detalhe_ajuste))
    return linhas


MENSAGEM_SEM_ELEVACAO = (
    "sem privilegio de administrador -- abra um PowerShell como administrador "
    "(botao direito -> Executar como administrador) e rode o setup de novo"
)


def registrar(executavel_python=None, raiz=None, executar=None, verificar_elevacao=None,
              abrir_banco=None, ler_sensores=None, caminho_db=None, pastas_lhm=None):
    """Registra as tres tarefas (coletor, overlay, LHM), cria o banco e
    confere o LHM. Devolve lista
    de (nome, ok, detalhe) -- uma entrada por verificacao, nao so por tarefa,
    porque `setup` e' o unico ponto do projeto que toca todos esses recursos
    de uma vez e precisa dizer exatamente qual falhou."""
    executar = executar if executar is not None else _executar
    verificar_elevacao = verificar_elevacao if verificar_elevacao is not None else elevado
    abrir_banco = abrir_banco if abrir_banco is not None else banco.abrir
    ler_sensores = ler_sensores if ler_sensores is not None else sensores.ler

    if congelado.ativo():
        # O `.exe` ja nao tem console e recebe o subcomando direto.
        executavel_python, aviso_console, prefixo = sys.executable, None, ""
    else:
        executavel_python = executavel_python or sys.executable
        executavel_python, aviso_console = _executavel_sem_console(executavel_python)
        raiz = Path(raiz) if raiz is not None else Path(__file__).resolve().parent.parent
        prefixo = f'"{raiz / "monitor.py"}" '

    resultados = []

    if not verificar_elevacao():
        # Nem tenta: `schtasks /RL HIGHEST` sem elevacao falha do mesmo jeito,
        # so que com uma mensagem generica do proprio schtasks em vez desta
        # orientacao. Falhar cedo com instrucao clara vale mais que a
        # confirmacao de "de fato teria falhado".
        resultados.append((NOME_TAREFA_COLETOR, False, MENSAGEM_SEM_ELEVACAO))
        resultados.append((NOME_TAREFA_LHM, False, MENSAGEM_SEM_ELEVACAO))
        resultados.append((NOME_TAREFA_OVERLAY, False, MENSAGEM_SEM_ELEVACAO))
    else:
        resultados.extend(_registrar_tarefa(
            executar, NOME_TAREFA_COLETOR, executavel_python,
            f"{prefixo}coletar", repetir=True,
        ))

        resultados.extend(_registrar_tarefa(
            executar, NOME_TAREFA_OVERLAY, executavel_python,
            f"{prefixo}overlay",
        ))

        lhm = achar_lhm(pastas_lhm)
        if lhm is None:
            resultados.append((
                NOME_TAREFA_LHM, False,
                "LibreHardwareMonitor.exe nao encontrado -- instale e rode o setup de novo",
            ))
        else:
            if congelado.ativo() and lhm.parent.parent == congelado.pasta_do_programa():
                try:
                    lhm_mod.configurar(lhm.parent)
                except Exception as erro:
                    resultados.append(("LibreHardwareMonitor (configuração)", False, str(erro)))
            resultados.extend(_registrar_tarefa(executar, NOME_TAREFA_LHM, str(lhm), "",
                                                repetir=True))

    if aviso_console:
        resultados.append(("pythonw.exe", False, aviso_console))

    try:
        abrir_banco(caminho_db)
        resultados.append(("Banco criado", True, str(caminho_db) if caminho_db else "ok"))
    except Exception as erro:
        resultados.append(("Banco criado", False, str(erro)))

    valores, motivo = ler_sensores()
    resultados.append((
        "LibreHardwareMonitor respondendo",
        valores is not None,
        "porta 8085 ok" if valores is not None else motivo,
    ))

    return resultados


def comando_remover_tarefa(nome):
    return ["schtasks", "/Delete", "/F", "/TN", nome]


def desinstalar(executar=None, verificar_elevacao=None, parar=None):
    """Remove as tres tarefas agendadas. Nao apaga dados: a pasta de dados
    (banco, log, fotos) fica para o usuario decidir. Devolve (nome, ok, detalhe)."""
    executar = executar if executar is not None else _executar
    verificar_elevacao = verificar_elevacao if verificar_elevacao is not None else elevado
    if not verificar_elevacao():
        return [(nome, False, MENSAGEM_SEM_ELEVACAO) for nome in NOMES_TAREFAS]
    resultados = []
    for nome in NOMES_TAREFAS:
        if parar is not None:
            try:
                parar(nome)
            except Exception:
                pass
        ok, detalhe = executar(comando_remover_tarefa(nome))
        resultados.append((nome, ok, "removida" if ok else detalhe))
    return resultados


def _executar(comando):
    try:
        # `schtasks` e `powershell` escrevem no cano na pagina OEM (cp850
        # aqui); `text=True` leria como cp1252 e a mensagem de falha do setup,
        # a que o dono colaria num relato, saia com "nÆo" no lugar de "não".
        concluido = subprocess.run(comando, capture_output=True, encoding="oem",
                                   errors="replace")
    except Exception as erro:
        return False, str(erro)
    if concluido.returncode != 0:
        return False, (concluido.stderr or concluido.stdout).strip()
    return True, "registrada"


# --- tarefas agendadas (leitura) -------------------------------------------

# Prazo da consulta ao Agendador. Medido em 23/10/2026: ~3 s para as tres
# tarefas (o PowerShell carrega o modulo ScheduledTasks a frio).
PRAZO_CONSULTA_TAREFAS_S = 30

# `LastTaskResult` que nao sao erro: 0 (terminou bem), 0x41301 (rodando agora)
# e 0x41303 (ainda nao rodou desde o registro).
RESULTADOS_SEM_ERRO = (0, 0x41301, 0x41303)
# "A instancia ja esta rodando": o gatilho de repeticao a cada 5 min com
# `IgnoreNew` e' recusado enquanto o processo vive, e o Agendador grava essa
# recusa como ultimo resultado. Com a tarefa `Running`, e' o sinal de que esta
# tudo certo (lido em 03/11/2026 no coletor e no LHM).
RESULTADO_REPETICAO_RECUSADA = 0x800710E0

REINICIOS_ESPERADOS = 3

_ESTADOS = {"Running": "rodando", "Ready": "pronta", "Queued": "na fila",
            "Disabled": "desativada"}


def script_ler_tarefas(nomes):
    """PowerShell de UMA linha, so' leitura (`Get-ScheduledTask` +
    `Get-ScheduledTaskInfo`), que devolve um JSON por tarefa."""
    lista = ",".join(_ps(n) for n in nomes)
    return (
        f"$r = foreach ($n in @({lista})) {{ "
        "$t = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue | Select-Object -First 1; "
        "if ($t) { $i = $t | Get-ScheduledTaskInfo; "
        "[pscustomobject]@{Nome=$n; Existe=$true; Estado=[string]$t.State; "
        "Resultado=$i.LastTaskResult; Limite=[string]$t.Settings.ExecutionTimeLimit; "
        "Reinicios=$t.Settings.RestartCount; "
        "Repete=[bool](@($t.Triggers | Where-Object "
        "{ $_.Repetition.Interval -and -not $_.Repetition.Duration }).Count)} } "
        "else { [pscustomobject]@{Nome=$n; Existe=$false} } }; "
        "ConvertTo-Json -InputObject @($r) -Compress"
    )


def _executar_leitura(comando):
    try:
        concluido = subprocess.run(
            comando, capture_output=True, encoding="oem", errors="replace",
            timeout=PRAZO_CONSULTA_TAREFAS_S,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"o PowerShell não respondeu em {PRAZO_CONSULTA_TAREFAS_S} s") from None
    except OSError as erro:
        raise RuntimeError(f"não consegui rodar o PowerShell -- {erro}") from None
    return concluido.returncode, concluido.stdout or "", concluido.stderr or ""


def ler_tarefas_agendadas(nomes=NOMES_TAREFAS, executar=None):
    """Lista de dicts (`Nome`, `Existe`, `Estado`, `Resultado`, `Limite`,
    `Reinicios`, `Repete`), uma por nome. So' LE o Agendador; levanta
    `RuntimeError` com o motivo se a consulta falhar -- `diagnosticar`
    transforma isso num item, nunca numa excecao."""
    import json

    executar = executar if executar is not None else _executar_leitura
    comando = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
               script_ler_tarefas(nomes)]
    codigo, saida, erro = executar(comando)
    if codigo != 0:
        raise RuntimeError((erro or saida).strip() or f"PowerShell saiu com {codigo}")
    try:
        lidas = json.loads(saida)
    except ValueError:
        raise RuntimeError(f"resposta inesperada do PowerShell: {saida.strip()[:200]!r}") from None
    if isinstance(lidas, dict):
        lidas = [lidas]
    if not isinstance(lidas, list):
        raise RuntimeError(f"resposta inesperada do PowerShell: {saida.strip()[:200]!r}")
    return lidas


def itens_tarefas(tarefas, overlay_ligado=True):
    """Um item por tarefa esperada. Falha se a tarefa nao existe, esta
    desativada, nao esta rodando (as tres sao processos que ficam vivos o
    logon inteiro -- o overlay so' com a chave Overlay ligada), terminou com
    erro, ou se falta algum ajuste do setup (limite de 72 h, reinicio
    automatico, repeticao do coletor e do LHM)."""
    por_nome = {t.get("Nome"): t for t in tarefas if isinstance(t, dict)}
    itens = []
    for nome in NOMES_TAREFAS:
        rotulo = f"Tarefa {nome}"
        tarefa = por_nome.get(nome)
        if tarefa is None or not tarefa.get("Existe"):
            itens.append((rotulo, False, "não registrada"))
            continue
        estado = tarefa.get("Estado")
        partes = [_ESTADOS.get(estado, str(estado))]
        problemas = []
        if estado == "Disabled":
            pass  # o proprio estado ja diz "desativada"
        elif estado != "Running":
            if nome == NOME_TAREFA_OVERLAY and not overlay_ligado:
                partes.append("chave Overlay desligada")
            else:
                problemas.append("não está rodando")
        resultado = tarefa.get("Resultado")
        if resultado is not None:
            resultado = int(resultado) & 0xFFFFFFFF
            recusa_esperada = (resultado == RESULTADO_REPETICAO_RECUSADA
                               and estado == "Running")
            if resultado not in RESULTADOS_SEM_ERRO and not recusa_esperada:
                problemas.append(f"último resultado 0x{resultado:X}")
        ajustes = []
        if tarefa.get("Limite") != "PT0S":
            ajustes.append(f"limite de tempo {tarefa.get('Limite') or 'padrão (72 h)'}")
        reinicios = tarefa.get("Reinicios")
        if reinicios is None or int(reinicios) < REINICIOS_ESPERADOS:
            ajustes.append("sem reinício automático")
        if nome in TAREFAS_COM_REPETICAO and not tarefa.get("Repete"):
            ajustes.append("sem o gatilho de repetição")
        if ajustes:
            comando_setup = ('"MyPC Monitor.exe" setup' if congelado.ativo()
                             else "python monitor.py setup")
            ajustes.append(f"rode `{comando_setup}` como administrador")
        ok = estado != "Disabled" and not problemas and not ajustes
        itens.append((rotulo, ok, "; ".join(partes + problemas + ajustes)))
    return itens


# --- diagnostico ------------------------------------------------------------

IDADE_MAXIMA_PROCESSOS_S = 60
# A agregacao roda de hora em hora e resume ate o ultimo minuto fechado: o
# minuto mais novo de `amostras_1min` chega a ~1 h de idade em operacao normal.
IDADE_MAXIMA_1MIN_S = 2 * 3600
# O checkpoint automatico do SQLite segura o WAL em ~4 MB (1.000 paginas;
# medido 4 MB em 22/10/2026). 25 vezes isso e' checkpoint travado por um
# leitor que nao solta.
WAL_MAXIMO_BYTES = 100 * 2**20
ESPACO_MINIMO_BYTES = 10 * 2**30


def _formatar_bytes(n):
    if n >= 2**30:
        return f"{n / 2**30:.1f} GB".replace(".", ",")
    if n >= 2**20:
        return f"{n / 2**20:.0f} MB"
    return f"{n // 1024} KB"


def _quando(instante):
    import time as _time

    return _time.strftime("%d/%m %H:%M", _time.localtime(instante))


def _espaco_livre_padrao(caminho):
    import shutil

    caminho = Path(caminho)
    return shutil.disk_usage(caminho.anchor or caminho.parent).free


def _caminho_da_conexao(conexao):
    for _seq, nome, arquivo in conexao.execute("PRAGMA database_list"):
        if nome == "main" and arquivo:
            return Path(arquivo)
    return None


def _item_idade(nome, instante, agora, maximo):
    if instante is None:
        return (nome, False, "nenhuma linha")
    idade = agora - instante
    return (nome, idade <= maximo, f"há {idade:.0f} s")


# Janela do item de sensores: ~60 s de amostras de 5 s. Um campo so' falha se
# ficou vazio em TODAS elas -- o LHM perde uma leitura de vez em quando
# (*timeout*; medido 7 de 17.150 amostras em 24 h, 22/10/2026), e uma lacuna
# isolada nao e' sensor quebrado.
AMOSTRAS_SENSORES = 12


def _item_sensores(conexao):
    nome = "Sensores no último minuto"
    cursor = conexao.execute(
        "SELECT * FROM amostras_5s ORDER BY timestamp DESC LIMIT ?", (AMOSTRAS_SENSORES,))
    linhas = cursor.fetchall()
    if not linhas:
        return (nome, False, "nenhuma amostra")
    colunas = [d[0] for d in cursor.description]
    # Regra 1: so' `None` e' vazio -- um sensor que leu 0 tem valor.
    vazios = {}
    for i, coluna in enumerate(colunas):
        if coluna == "timestamp":
            continue
        n = sum(1 for linha in linhas if linha[i] is None)
        if n:
            vazios[coluna] = n
    total = len(linhas)
    from mypc_monitor import local

    # `local.json`: o que esta maquina nao tem nao e' sensor quebrado.
    sem_sensor = local.campos_sem_sensor()
    ausentes = [c for c, n in vazios.items() if n == total and c in sem_sensor]
    sempre = [c for c, n in vazios.items() if n == total and c not in sem_sensor]
    isolados = [f"{c} ({n} de {total})" for c, n in vazios.items() if n < total]
    partes = []
    if sempre:
        partes.append(f"{len(sempre)} sem valor nas últimas {total} amostras: {', '.join(sempre)}")
    if isolados:
        partes.append(f"lacunas isoladas: {', '.join(isolados)}")
    if ausentes:
        partes.append(f"sem sensor nesta máquina: {', '.join(ausentes)}")
    if not partes:
        partes.append(f"todos os {len(colunas) - 1} campos com valor nas últimas {total} amostras")
    return (nome, not sempre, "; ".join(partes))


def _item_banco_acessivel(conexao):
    conexao.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
    return ("Banco acessivel", True, "ok")


def _item_ultima_amostra(conexao, agora):
    linhas = banco.ler_intervalo(conexao, agora - 3600, agora)
    if not linhas:
        return ("Última amostra", False, "nenhuma na última hora")
    idade = agora - linhas[-1]["timestamp"]
    return ("Última amostra", idade <= IDADE_MAXIMA_AMOSTRA_S, f"há {idade:.0f} s")


def _item_varredura(conexao, agora):
    import sqlite3

    from mypc_monitor.armazenamento import historico

    nome = "Última varredura de discos"
    try:
        pedido = historico.ultimo_pedido_relevante(conexao)
    except sqlite3.OperationalError as erro:
        # Sem a tabela o armazenamento nunca rodou neste banco: nada falhou.
        if "no such table" in str(erro):
            return (nome, True, "nenhuma varredura registrada")
        raise
    if pedido is None:
        return (nome, True, "nenhuma varredura registrada")
    instante = pedido["concluido_em"] or pedido["iniciado_em"] or pedido["pedido_em"]
    quando = _quando(instante) if instante is not None else "?"
    if pedido["estado"] == "com_erro":
        return (nome, False, f"com erro em {quando} -- {pedido['erro']}")
    if pedido["estado"] == "rodando" and pedido["iniciado_em"] is not None \
            and agora - pedido["iniciado_em"] > historico.VARREDURA_MORTA_S:
        return (nome, False, f"parada em 'rodando' desde {quando}")
    return (nome, True, f"{pedido['estado']} em {quando}")


def _item_tamanhos(caminho_db, caminho_log):
    nome = "Tamanho do banco e do log"
    tamanho_db = caminho_db.stat().st_size
    wal = Path(str(caminho_db) + "-wal")
    tamanho_wal = wal.stat().st_size if wal.is_file() else 0
    log = Path(caminho_log)
    texto_log = f"log {_formatar_bytes(log.stat().st_size)}" if log.is_file() else "log ausente"
    detalhe = (f"banco {_formatar_bytes(tamanho_db)} · WAL {_formatar_bytes(tamanho_wal)} "
               f"· {texto_log}")
    if tamanho_wal > WAL_MAXIMO_BYTES:
        return (nome, False, f"{detalhe} -- WAL acima de {_formatar_bytes(WAL_MAXIMO_BYTES)}: "
                             "checkpoint travado por algum leitor?")
    return (nome, True, detalhe)


def _item_espaco(caminho_db, espaco_livre):
    nome = "Espaço livre no disco do banco"
    livre = espaco_livre(caminho_db)
    detalhe = f"{_formatar_bytes(livre)} livres em {Path(caminho_db).anchor or caminho_db}"
    if livre < ESPACO_MINIMO_BYTES:
        return (nome, False, f"{detalhe} -- abaixo de {_formatar_bytes(ESPACO_MINIMO_BYTES)}")
    return (nome, True, detalhe)


def _seguro(nome, funcao, *args):
    """Um item que quebra vira item falho; nunca derruba o diagnostico."""
    try:
        return funcao(*args)
    except Exception as erro:
        return (nome, False, f"não consegui conferir -- {erro}")


def diagnosticar(conexao=None, ler_sensores=None, relogio=None, caminho_db=None,
                 caminho_log=None, ler_log=None, ler_tarefas=None, espaco_livre=None,
                 caminho_overlay=None):
    """Lista de (item, ok, detalhe). So' le: o banco abre com
    `abrir_leitura` (nunca cria o arquivo nem migra coluna disputando com o
    coletor) e as tarefas sao lidas com `Get-ScheduledTask`."""
    import time as _time

    ler_sensores = ler_sensores if ler_sensores is not None else sensores.ler
    relogio = relogio if relogio is not None else _time.time
    ler_log = ler_log if ler_log is not None else log_coletor.ultimas_linhas
    # Resolvido na chamada, nao na definicao: os testes trocam o atributo do
    # modulo para nunca consultar o Agendador desta maquina.
    ler_tarefas = ler_tarefas if ler_tarefas is not None else ler_tarefas_agendadas
    espaco_livre = espaco_livre if espaco_livre is not None else _espaco_livre_padrao
    caminho_log = Path(caminho_log) if caminho_log is not None else log_coletor.CAMINHO_PADRAO
    itens = []

    lhm = achar_lhm()
    itens.append((
        "LibreHardwareMonitor instalado",
        lhm is not None,
        str(lhm) if lhm else "nao encontrado",
    ))

    valores, motivo = ler_sensores()
    itens.append((
        "LibreHardwareMonitor respondendo",
        valores is not None,
        "porta 8085 ok" if valores is not None else motivo,
    ))

    linhas_log = ler_log(caminho_log)
    if linhas_log is None:
        itens.append(("Log do coletor", False, "arquivo nao existe"))
    elif not linhas_log:
        itens.append(("Log do coletor", True, "arquivo vazio"))
    else:
        itens.append(("Log do coletor", True, " | ".join(linhas_log)))

    # Antes do banco, de proposito: sem banco e' quando mais importa saber se
    # a tarefa do coletor existe e esta rodando.
    try:
        from mypc_monitor.gui import overlay_preferencias  # so' json, sem Qt

        itens.extend(itens_tarefas(
            ler_tarefas(), overlay_ligado=overlay_preferencias.ligado(caminho_overlay)))
    except Exception as erro:
        itens.append(("Tarefas agendadas", False, f"não consegui consultar -- {erro}"))

    propria = conexao is None
    if propria:
        caminho = Path(caminho_db) if caminho_db is not None else banco.CAMINHO_PADRAO
        if not caminho.is_file():
            itens.append(("Banco acessivel", False, f"arquivo não existe: {caminho}"))
            return itens
        try:
            conexao = banco.abrir_leitura(caminho)
        except Exception as erro:
            itens.append(("Banco acessivel", False, str(erro)))
            return itens
    else:
        caminho = _caminho_da_conexao(conexao)
    try:
        # `abrir_leitura` abre sem ler nada: banco travado ou corrompido so'
        # aparece na primeira consulta. Ela vai aqui, embrulhada, para virar o
        # item falho "Banco acessivel" -- nunca um traceback.
        acesso = _seguro("Banco acessivel", _item_banco_acessivel, conexao)
        itens.append(acesso)
        if not acesso[1]:
            return itens
        agora = relogio()
        itens.append(_seguro("Última amostra", _item_ultima_amostra, conexao, agora))

        def maximo(sql):
            return conexao.execute(sql).fetchone()[0]

        itens.append(_seguro("Sensores no último minuto", _item_sensores, conexao))
        itens.append(_seguro(
            "Última leitura de processos",
            lambda: _item_idade("Última leitura de processos",
                                maximo("SELECT MAX(timestamp) FROM processos_5s"),
                                agora, IDADE_MAXIMA_PROCESSOS_S)))
        itens.append(_seguro(
            "Último minuto agregado",
            lambda: _item_idade("Último minuto agregado",
                                maximo("SELECT MAX(minuto) FROM amostras_1min"),
                                agora, IDADE_MAXIMA_1MIN_S)))
        itens.append(_seguro("Importação do SRUM",
                             lambda: item_srum(banco.ultima_importacao_srum(conexao), agora)))
        itens.append(_seguro("Última varredura de discos", _item_varredura, conexao, agora))
        if caminho is not None:
            itens.append(_seguro("Tamanho do banco e do log", _item_tamanhos,
                                 caminho, caminho_log))
            itens.append(_seguro("Espaço livre no disco do banco", _item_espaco,
                                 caminho, espaco_livre))
    finally:
        if propria:
            conexao.close()
    return itens
