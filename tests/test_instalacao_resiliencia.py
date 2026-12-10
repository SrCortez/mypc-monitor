"""Resiliencia das tarefas agendadas e itens novos do diagnostico (auditoria
de 22/10/2026: 5-instalacao I1, I2, M1, M6, M7).

Nada aqui registra, altera ou consulta tarefa agendada de verdade: os
comandos do setup sao conferidos pelo texto (e pelo parser do PowerShell, sem
executar), e a leitura das tarefas usa um executor injetado ou a captura real
versionada em `tests/dados/tarefas-capturadas.json`.
"""

import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mypc_monitor import banco, instalacao

DADOS = Path(__file__).resolve().parent / "dados"


def _tarefas_capturadas():
    """Saida REAL de `ler_tarefas_agendadas` nesta maquina (23/10/2026), antes
    de o setup novo rodar: coletor e LHM rodando sem reinicio automatico, e a
    tarefa do overlay ainda nao registrada."""
    return json.loads((DADOS / "tarefas-capturadas.json").read_text(encoding="utf-8"))


def _executar_espiao(chamadas):
    def executar(comando):
        chamadas.append(comando)
        return True, "registrada"
    return executar


# --- resiliencia das tarefas (I1, M7) -------------------------------------

def test_comando_de_reinicio_e_bateria_mexe_so_nesses_campos():
    comando = instalacao.comando_reinicio_e_bateria("MyPC Monitor - Coletor")
    assert comando[0].lower().startswith("powershell")
    script = comando[-1]
    # Mesmo padrao do limite de tempo: pegar as configuracoes, mudar, devolver.
    assert script.startswith("$s = (Get-ScheduledTask -TaskName 'MyPC Monitor - Coletor').Settings; ")
    assert "$s.RestartCount = 3; " in script
    assert "$s.RestartInterval = 'PT1M'; " in script
    assert "$s.StartWhenAvailable = $true; " in script
    assert "$s.DisallowStartIfOnBatteries = $false; " in script
    assert "$s.StopIfGoingOnBatteries = $false; " in script
    assert script.endswith(
        "Set-ScheduledTask -TaskName 'MyPC Monitor - Coletor' -Settings $s | Out-Null")
    assert "PT0S" not in script  # o limite de tempo continua no seu proprio comando


def test_comando_de_repeticao_soma_um_gatilho_a_cada_5_min_sem_duplicar_instancia():
    comando = instalacao.comando_gatilho_de_repeticao("MyPC Monitor - Coletor")
    script = comando[-1]
    assert "$t = Get-ScheduledTask -TaskName 'MyPC Monitor - Coletor'; " in script
    assert "$s = $t.Settings; " in script
    assert "$s.MultipleInstances = 'IgnoreNew'; " in script
    assert "New-ScheduledTaskTrigger -Once -At (Get-Date) " in script
    assert "-RepetitionInterval (New-TimeSpan -Minutes 5)" in script
    # Mantem o gatilho de logon e troca um gatilho de repeticao antigo, se houver.
    assert ("$t.Triggers | Where-Object "
            "{ $_.CimClass.CimClassName -ne 'MSFT_TaskTimeTrigger' }") in script
    assert "Set-ScheduledTask -TaskName 'MyPC Monitor - Coletor' -Trigger $g -Settings $s" in script


def test_scripts_do_setup_sao_powershell_valido():
    # O parser do PowerShell, sem executar nada: aspas ou chaves erradas so'
    # apareceriam no `setup` como administrador, sem teste nenhum.
    powershell = shutil.which("powershell")
    if powershell is None:
        pytest.skip("powershell nao encontrado")
    scripts = [
        instalacao.comando_sem_limite_de_tempo("A B")[-1],
        instalacao.comando_reinicio_e_bateria("A B")[-1],
        instalacao.comando_gatilho_de_repeticao("A B")[-1],
        instalacao.script_ler_tarefas(("A B", "C")),
    ]
    verificador = (
        "$erros = 0; foreach ($l in [Console]::In.ReadToEnd() -split \"`n\") { "
        "if ($l.Trim()) { $e = $null; "
        "[void][System.Management.Automation.Language.Parser]::ParseInput($l, [ref]$null, [ref]$e); "
        "$erros += @($e).Count } }; $erros"
    )
    concluido = subprocess.run(
        [powershell, "-NoProfile", "-NonInteractive", "-Command", verificador],
        input="\n".join(scripts), capture_output=True, text=True, timeout=60,
    )
    assert concluido.stdout.strip() == "0", concluido.stdout + concluido.stderr


def test_registrar_aplica_reinicio_nas_tres_e_repeticao_no_coletor_e_no_lhm(tmp_path):
    pasta_lhm = tmp_path / "LibreHardwareMonitor"
    pasta_lhm.mkdir()
    (pasta_lhm / "LibreHardwareMonitor.exe").write_text("", encoding="utf-8")
    chamadas = []
    resultados = instalacao.registrar(
        executavel_python=str(tmp_path / "python.exe"),
        raiz=tmp_path,
        executar=_executar_espiao(chamadas),
        verificar_elevacao=lambda: True,
        abrir_banco=lambda _caminho: None,
        ler_sensores=lambda: ({"cpu_temp": 1.0}, ""),
        pastas_lhm=[tmp_path],
    )
    reinicios = [c for c in chamadas if "RestartCount" in c[-1]]
    repeticoes = [c for c in chamadas if "RepetitionInterval" in c[-1]]
    assert len(reinicios) == 3
    for nome in instalacao.NOMES_TAREFAS:
        assert sum(f"'{nome}'" in c[-1] for c in reinicios) == 1
    # Coletor e LHM ganham a repeticao; o overlay nao (o dono o fecha de proposito).
    assert len(repeticoes) == 2
    for nome in (instalacao.NOME_TAREFA_COLETOR, instalacao.NOME_TAREFA_LHM):
        assert sum(f"'{nome}'" in c[-1] for c in repeticoes) == 1
    assert not any(f"'{instalacao.NOME_TAREFA_OVERLAY}'" in c[-1] for c in repeticoes)
    nomes = [r[0] for r in resultados]
    for nome in instalacao.NOMES_TAREFAS:
        assert f"{nome} (reinício automático)" in nomes
    assert f"{instalacao.NOME_TAREFA_COLETOR} (repetição a cada 5 min)" in nomes
    assert f"{instalacao.NOME_TAREFA_LHM} (repetição a cada 5 min)" in nomes
    assert f"{instalacao.NOME_TAREFA_OVERLAY} (repetição a cada 5 min)" not in nomes


def test_reinicio_automatico_nao_se_vende_como_protecao_contra_queda(tmp_path):
    # Nao provado que o Agendador reinicie um programa que terminou com
    # codigo != 0: o texto do setup nao pode prometer isso.
    resultados = instalacao.registrar(
        executavel_python=str(tmp_path / "python.exe"),
        raiz=tmp_path,
        executar=_executar_espiao([]),
        verificar_elevacao=lambda: True,
        abrir_banco=lambda _caminho: None,
        ler_sensores=lambda: ({"cpu_temp": 1.0}, ""),
        pastas_lhm=[],
    )
    item = [r for r in resultados
            if r[0] == f"{instalacao.NOME_TAREFA_COLETOR} (reinício automático)"][0]
    assert "nao cobre queda" in item[2]


def test_consulta_so_conta_repeticao_indefinida():
    script = instalacao.script_ler_tarefas(instalacao.NOMES_TAREFAS)
    assert "$_.Repetition.Interval -and -not $_.Repetition.Duration" in script


def test_reinicio_e_repeticao_so_se_a_criacao_deu_certo(tmp_path):
    chamadas = []

    def executar(comando):
        chamadas.append(comando)
        return False, "ERRO: Acesso negado"

    instalacao.registrar(
        executavel_python=str(tmp_path / "python.exe"),
        raiz=tmp_path,
        executar=executar,
        verificar_elevacao=lambda: True,
        abrir_banco=lambda _caminho: None,
        ler_sensores=lambda: ({"cpu_temp": 1.0}, ""),
        pastas_lhm=[],
    )
    assert len(chamadas) == 2  # coletor e overlay; o LHM nem foi achado
    assert all(c[:2] == ["schtasks", "/Create"] for c in chamadas)


def test_falha_na_repeticao_aparece_sozinha(tmp_path):
    def executar(comando):
        if "RepetitionInterval" in comando[-1]:
            return False, "Set-ScheduledTask: acesso negado"
        return True, "registrada"

    resultados = instalacao.registrar(
        executavel_python=str(tmp_path / "python.exe"),
        raiz=tmp_path,
        executar=executar,
        verificar_elevacao=lambda: True,
        abrir_banco=lambda _caminho: None,
        ler_sensores=lambda: ({"cpu_temp": 1.0}, ""),
        pastas_lhm=[],
    )
    por_nome = {r[0]: r for r in resultados}
    assert por_nome[instalacao.NOME_TAREFA_COLETOR][1] is True
    assert por_nome[f"{instalacao.NOME_TAREFA_COLETOR} (reinício automático)"][1] is True
    repeticao = por_nome[f"{instalacao.NOME_TAREFA_COLETOR} (repetição a cada 5 min)"]
    assert repeticao[1] is False and "acesso negado" in repeticao[2]


# --- _executar (M6) -------------------------------------------------------

def test_executar_decodifica_a_saida_na_pagina_oem():
    # `schtasks` e `powershell` escrevem no cano na pagina OEM (cp850 aqui);
    # lida como cp1252, "não" virava "nÆo" na mensagem de falha do setup.
    comando = [sys.executable, "-c",
               "import sys; sys.stdout.buffer.write('ERRO: o sistema não pode'.encode('oem')); "
               "sys.exit(1)"]
    ok, detalhe = instalacao._executar(comando)
    assert ok is False
    assert detalhe == "ERRO: o sistema não pode"


# --- leitura das tarefas (I2) ---------------------------------------------

def test_ler_tarefas_agendadas_falhas_do_executor_viram_runtimeerror():
    with pytest.raises(RuntimeError, match="acesso negado"):
        instalacao.ler_tarefas_agendadas(("A",), lambda _cmd: (1, "", "acesso negado"))
    with pytest.raises(RuntimeError, match="resposta inesperada"):
        instalacao.ler_tarefas_agendadas(("A",), lambda _cmd: (0, "lixo", ""))
    lidas = instalacao.ler_tarefas_agendadas(
        ("A",), lambda _cmd: (0, '[{"Nome":"A","Existe":false}]', ""))
    assert lidas == [{"Nome": "A", "Existe": False}]


def test_ler_tarefas_agendadas_executor_padrao_sem_janela_e_com_prazo(monkeypatch):
    visto = {}

    def run_falso(comando, **kwargs):
        visto["comando"] = comando
        visto.update(kwargs)
        return subprocess.CompletedProcess(comando, 0, '[{"Nome":"A","Existe":false}]', "")

    monkeypatch.setattr(subprocess, "run", run_falso)
    instalacao.ler_tarefas_agendadas(("A",))
    assert visto["creationflags"] & subprocess.CREATE_NO_WINDOW
    assert visto["timeout"] == instalacao.PRAZO_CONSULTA_TAREFAS_S
    # So' leitura: nenhum verbo que altere tarefa.
    script = visto["comando"][-1]
    assert "Get-ScheduledTask" in script
    for verbo in ("Set-ScheduledTask", "Register-ScheduledTask", "Start-ScheduledTask",
                  "Stop-ScheduledTask", "Unregister-ScheduledTask", "Disable-ScheduledTask"):
        assert verbo not in script


def test_ler_tarefas_agendadas_prazo_estourado_vira_runtimeerror(monkeypatch):
    def run_lento(comando, **kwargs):
        raise subprocess.TimeoutExpired(comando, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", run_lento)
    with pytest.raises(RuntimeError, match="não respondeu"):
        instalacao.ler_tarefas_agendadas(("A",))


def test_itens_tarefas_da_captura_real():
    itens = {i[0]: i for i in instalacao.itens_tarefas(_tarefas_capturadas())}
    assert len(itens) == 3
    coletor = itens[f"Tarefa {instalacao.NOME_TAREFA_COLETOR}"]
    lhm = itens[f"Tarefa {instalacao.NOME_TAREFA_LHM}"]
    overlay = itens[f"Tarefa {instalacao.NOME_TAREFA_OVERLAY}"]
    # Rodando, mas sem reinicio automatico: o setup novo ainda nao rodou.
    assert coletor[1] is False
    assert "rodando" in coletor[2] and "sem reinício automático" in coletor[2]
    assert lhm[1] is False and "rodando" in lhm[2]
    assert "sem o gatilho de repetição" in coletor[2]
    assert "sem o gatilho de repetição" in lhm[2]
    assert overlay == (f"Tarefa {instalacao.NOME_TAREFA_OVERLAY}", False, "não registrada")


def _tarefa_boa(nome, **mudar):
    base = [t for t in _tarefas_capturadas() if t["Existe"]][0]
    tarefa = copy.deepcopy(base)
    tarefa.update({"Nome": nome, "Reinicios": 3, "Repete": True})
    tarefa.update(mudar)
    return tarefa


def test_itens_tarefas_ok_quando_tudo_aplicado():
    itens = instalacao.itens_tarefas([_tarefa_boa(n) for n in instalacao.NOMES_TAREFAS])
    assert len(itens) == 3
    assert all(i[1] is True for i in itens), itens


def test_itens_tarefas_aponta_parada_desativada_limite_e_sem_repeticao():
    c, l, o = instalacao.NOMES_TAREFAS
    casos = {
        c: (_tarefa_boa(c, Estado="Ready", Resultado=1), ("não está rodando", "0x1")),
        l: (_tarefa_boa(l, Estado="Disabled"), ("desativada",)),
        o: (_tarefa_boa(o, Limite="PT72H"), ("PT72H",)),
    }
    itens = {i[0]: i for i in instalacao.itens_tarefas([v[0] for v in casos.values()])}
    assert len(itens) == 3
    for nome, (_tarefa, trechos) in casos.items():
        item = itens[f"Tarefa {nome}"]
        assert item[1] is False
        for trecho in trechos:
            assert trecho in item[2], item
    sem_repeticao = {i[0]: i for i in instalacao.itens_tarefas(
        [_tarefa_boa(n, Repete=False) for n in instalacao.NOMES_TAREFAS])}
    for nome in (c, l):
        item = sem_repeticao[f"Tarefa {nome}"]
        assert item[1] is False and "repetição" in item[2]
    # O overlay nao precisa do gatilho de repeticao.
    assert sem_repeticao[f"Tarefa {o}"][1] is True


def _tarefas_capturadas_depois_do_setup():
    """Saida REAL de `ler_tarefas_agendadas` em 03/11/2026, com o setup novo
    aplicado: coletor e LHM rodando com o ultimo resultado 0x800710E0 (o
    gatilho de repeticao recusado pelo `IgnoreNew`), e o overlay pronto, nao
    rodando, com a chave Overlay desligada."""
    return json.loads(
        (DADOS / "tarefas-capturadas-20261103.json").read_text(encoding="utf-8"))


def test_itens_tarefas_da_captura_depois_do_setup_com_overlay_desligado_e_ok():
    itens = instalacao.itens_tarefas(
        _tarefas_capturadas_depois_do_setup(), overlay_ligado=False)
    assert len(itens) == 3
    assert all(i[1] is True for i in itens), itens
    overlay = [i for i in itens if i[0] == f"Tarefa {instalacao.NOME_TAREFA_OVERLAY}"][0]
    assert "chave Overlay desligada" in overlay[2]


def test_itens_tarefas_overlay_pronto_com_a_chave_ligada_continua_falha():
    itens = {i[0]: i for i in instalacao.itens_tarefas(
        _tarefas_capturadas_depois_do_setup(), overlay_ligado=True)}
    overlay = itens[f"Tarefa {instalacao.NOME_TAREFA_OVERLAY}"]
    assert overlay[1] is False and "não está rodando" in overlay[2]
    # O 0x800710E0 do coletor e do LHM nao depende da chave.
    assert itens[f"Tarefa {instalacao.NOME_TAREFA_COLETOR}"][1] is True


def test_itens_tarefas_recusa_da_repeticao_so_e_ok_com_a_tarefa_rodando():
    c = instalacao.NOME_TAREFA_COLETOR
    # O PowerShell devolve sem sinal; o valor com sinal vale o mesmo.
    for resultado in (2147946720, -2147020576):
        rodando = instalacao.itens_tarefas([_tarefa_boa(c, Resultado=resultado)])[0]
        assert rodando[1] is True, rodando
        parada = instalacao.itens_tarefas(
            [_tarefa_boa(c, Estado="Ready", Resultado=resultado)])[0]
        assert parada[1] is False and "0x800710E0" in parada[2], parada


def test_diagnostico_le_a_chave_overlay_do_arquivo(tmp_path):
    arquivo = tmp_path / "overlay.json"
    arquivo.write_text('{"ligado": false}', encoding="utf-8")
    itens = instalacao.diagnosticar(
        ler_sensores=lambda: ({"cpu_temp": 60.0}, ""), caminho_db=tmp_path / "nao.db",
        caminho_log=tmp_path / "c.log", espaco_livre=lambda _c: 500 * 2**30,
        ler_tarefas=_tarefas_capturadas_depois_do_setup, caminho_overlay=arquivo,
    )
    assert _item(itens, f"Tarefa {instalacao.NOME_TAREFA_OVERLAY}")[1] is True
    arquivo.write_text('{"ligado": true}', encoding="utf-8")
    itens = instalacao.diagnosticar(
        ler_sensores=lambda: ({"cpu_temp": 60.0}, ""), caminho_db=tmp_path / "nao.db",
        caminho_log=tmp_path / "c.log", espaco_livre=lambda _c: 500 * 2**30,
        ler_tarefas=_tarefas_capturadas_depois_do_setup, caminho_overlay=arquivo,
    )
    assert _item(itens, f"Tarefa {instalacao.NOME_TAREFA_OVERLAY}")[1] is False


def test_itens_tarefas_tarefa_que_a_consulta_nao_devolveu_e_falha():
    itens = instalacao.itens_tarefas([_tarefa_boa(instalacao.NOME_TAREFA_COLETOR)])
    assert len(itens) == 3
    faltando = [i for i in itens if i[0] != f"Tarefa {instalacao.NOME_TAREFA_COLETOR}"]
    assert all(i[1] is False for i in faltando)


# --- diagnostico (I2, M1) -------------------------------------------------

def _diagnosticar(conexao, agora, **kwargs):
    kwargs.setdefault("ler_sensores", lambda: ({"cpu_temp": 60.0}, ""))
    kwargs.setdefault("espaco_livre", lambda _caminho: 500 * 2**30)
    kwargs.setdefault("ler_tarefas", _tarefas_capturadas)
    return instalacao.diagnosticar(conexao=conexao, relogio=lambda: agora, **kwargs)


def _item(itens, nome):
    achados = [i for i in itens if i[0] == nome]
    assert len(achados) == 1, [i[0] for i in itens]
    return achados[0]


def test_diagnostico_com_banco_inexistente_falha_e_nao_cria_o_arquivo(tmp_path):
    caminho = tmp_path / "nao-existe.db"
    itens = instalacao.diagnosticar(
        ler_sensores=lambda: ({"cpu_temp": 60.0}, ""), caminho_db=caminho,
        caminho_log=tmp_path / "c.log", espaco_livre=lambda _c: 500 * 2**30,
        ler_tarefas=_tarefas_capturadas,
    )
    item = _item(itens, "Banco acessivel")
    assert item[1] is False
    assert "não existe" in item[2]
    assert not caminho.exists()
    # As tarefas sao conferidas mesmo sem banco: e' quando mais importam.
    assert any(i[0].startswith("Tarefa ") for i in itens)


def test_diagnostico_abre_o_banco_so_para_leitura(tmp_path, monkeypatch):
    caminho = tmp_path / "d.db"
    banco.abrir(caminho).close()

    def proibido(*_a, **_k):
        raise AssertionError("diagnostico nao pode usar banco.abrir")

    monkeypatch.setattr(banco, "abrir", proibido)
    itens = instalacao.diagnosticar(
        ler_sensores=lambda: ({"cpu_temp": 60.0}, ""), caminho_db=caminho,
        caminho_log=tmp_path / "c.log", espaco_livre=lambda _c: 500 * 2**30,
        ler_tarefas=_tarefas_capturadas,
    )
    assert _item(itens, "Banco acessivel")[1] is True


def test_falha_ao_consultar_as_tarefas_vira_item_e_nao_excecao(tmp_path):
    conexao = banco.abrir(tmp_path / "d.db")

    def quebra():
        raise RuntimeError("powershell não respondeu em 30 s")

    try:
        itens = _diagnosticar(conexao, 1000.0, ler_tarefas=quebra)
    finally:
        conexao.close()
    item = _item(itens, "Tarefas agendadas")
    assert item[1] is False and "30 s" in item[2]


def test_diagnostico_aponta_varredura_com_erro(tmp_path):
    from mypc_monitor.armazenamento import historico

    conexao = banco.abrir(tmp_path / "d.db")
    try:
        # Sem a tabela (armazenamento nunca rodou): nada falhou.
        assert _item(_diagnosticar(conexao, 1000.0), "Última varredura de discos")[1] is True
        historico.criar_tabelas(conexao)
        pid = historico.pedir(conexao, 900.0, "diario")
        historico.marcar(conexao, pid, "concluido", 950.0)
        assert _item(_diagnosticar(conexao, 1000.0), "Última varredura de discos")[1] is True
        pid = historico.pedir(conexao, 960.0, "diario")
        historico.marcar(conexao, pid, "com_erro", 970.0, erro="PermissionError: E:")
        item = _item(_diagnosticar(conexao, 1000.0), "Última varredura de discos")
    finally:
        conexao.close()
    assert item[1] is False and "PermissionError: E:" in item[2]


def test_diagnostico_idade_dos_processos_e_dos_minutos(tmp_path):
    agora = 1_000_000_020.0
    conexao = banco.abrir(tmp_path / "d.db")
    try:
        itens = _diagnosticar(conexao, agora)
        assert _item(itens, "Última leitura de processos")[1] is False
        assert _item(itens, "Último minuto agregado")[1] is False
        conexao.execute("INSERT INTO processos_5s VALUES (?, 0, 1, 10)", (agora - 5,))
        conexao.execute("INSERT INTO amostras_1min (minuto) VALUES (?)", (agora - 3600,))
        conexao.commit()
        itens = _diagnosticar(conexao, agora)
        assert _item(itens, "Última leitura de processos")[1] is True
        assert _item(itens, "Último minuto agregado")[1] is True
        itens = _diagnosticar(conexao, agora + 3 * 3600)
        assert _item(itens, "Última leitura de processos")[1] is False
        assert _item(itens, "Último minuto agregado")[1] is False
    finally:
        conexao.close()


SENSORES = "Sensores no último minuto"


def _gravar_seguidas(conexao, agora, amostras):
    """Grava `amostras` (mais antiga primeiro) a cada 5 s, terminando em agora-5."""
    for i, amostra in enumerate(amostras):
        banco.gravar(conexao, agora - 5 * (len(amostras) - i), amostra)


def test_sensores_sem_amostra_falha(tmp_path):
    conexao = banco.abrir(tmp_path / "d.db")
    try:
        item = _item(_diagnosticar(conexao, 1_000_000_020.0), SENSORES)
    finally:
        conexao.close()
    assert item == (SENSORES, False, "nenhuma amostra")


def test_sensores_lacuna_isolada_aparece_mas_nao_falha(tmp_path):
    # O LHM perde uma leitura de vez em quando (timeout): nao e' sensor quebrado.
    from mypc_monitor import campos

    agora = 1_000_000_020.0
    cheia = {nome: 1.0 for nome in campos.NOMES}
    conexao = banco.abrir(tmp_path / "d.db")
    try:
        _gravar_seguidas(conexao, agora, [cheia] * 11 + [dict(cheia, cpu_temp=None)])
        item = _item(_diagnosticar(conexao, agora), SENSORES)
    finally:
        conexao.close()
    assert item[1] is True
    assert "lacunas isoladas: cpu_temp (1 de 12)" in item[2]


def test_sensores_vazio_nas_12_ultimas_falha(tmp_path):
    from mypc_monitor import campos

    agora = 1_000_000_020.0
    cheia = {nome: 1.0 for nome in campos.NOMES}
    vazia = dict(cheia, cpu_temp=None, gpu_watts=None)
    conexao = banco.abrir(tmp_path / "d.db")
    try:
        # A 13a (mais antiga) tem valor: fora da janela, nao salva o item.
        _gravar_seguidas(conexao, agora, [cheia] + [vazia] * 12)
        item = _item(_diagnosticar(conexao, agora), SENSORES)
    finally:
        conexao.close()
    assert item[1] is False
    assert "2 sem valor nas últimas 12 amostras: cpu_temp, gpu_watts" in item[2]
    assert "cpu_uso" not in item[2]


def test_sensores_com_uma_leitura_boa_na_janela_nao_falha(tmp_path):
    from mypc_monitor import campos

    agora = 1_000_000_020.0
    cheia = {nome: 1.0 for nome in campos.NOMES}
    vazia = dict(cheia, cpu_temp=None)
    conexao = banco.abrir(tmp_path / "d.db")
    try:
        _gravar_seguidas(conexao, agora, [cheia] + [vazia] * 11)
        item = _item(_diagnosticar(conexao, agora), SENSORES)
    finally:
        conexao.close()
    assert item[1] is True
    assert "cpu_temp (11 de 12)" in item[2]


def test_diagnostico_sensor_que_leu_zero_nao_e_vazio(tmp_path):
    # Regra 1: zero e' zero, nunca ausencia.
    from mypc_monitor import campos

    agora = 1_000_000_020.0
    conexao = banco.abrir(tmp_path / "d.db")
    try:
        banco.gravar(conexao, agora - 5, {nome: 0.0 for nome in campos.NOMES})
        item = _item(_diagnosticar(conexao, agora), SENSORES)
    finally:
        conexao.close()
    assert item[1] is True
    assert "lacunas" not in item[2]


def test_banco_corrompido_vira_item_falho_e_nao_traceback(tmp_path):
    caminho = tmp_path / "d.db"
    caminho.write_bytes(b"isto nao e' um banco SQLite" * 200)
    itens = instalacao.diagnosticar(
        ler_sensores=lambda: ({"cpu_temp": 60.0}, ""), caminho_db=caminho,
        caminho_log=tmp_path / "c.log", espaco_livre=lambda _c: 500 * 2**30,
        ler_tarefas=_tarefas_capturadas,
    )
    item = _item(itens, "Banco acessivel")
    assert item[1] is False and "não consegui conferir" in item[2]


def test_varredura_rodando_morta_usa_o_mesmo_corte_do_historico(tmp_path):
    from mypc_monitor.armazenamento import historico

    conexao = banco.abrir(tmp_path / "d.db")
    try:
        historico.criar_tabelas(conexao)
        pid = historico.pedir(conexao, 900.0, "diario")
        historico.marcar(conexao, pid, "rodando", 1000.0)
        no_limite = 1000.0 + historico.VARREDURA_MORTA_S
        assert _item(_diagnosticar(conexao, no_limite), "Última varredura de discos")[1] is True
        item = _item(_diagnosticar(conexao, no_limite + 1), "Última varredura de discos")
    finally:
        conexao.close()
    assert item[1] is False and "rodando" in item[2]


def test_diagnostico_tamanhos_do_banco_wal_e_log(tmp_path):
    caminho_log = tmp_path / "coletor.log"
    caminho_log.write_bytes(b"x" * 2048)
    conexao = banco.abrir(tmp_path / "d.db")
    try:
        item = _item(_diagnosticar(conexao, 1000.0, caminho_log=caminho_log),
                     "Tamanho do banco e do log")
    finally:
        conexao.close()
    assert item[1] is True
    assert "banco" in item[2] and "WAL" in item[2] and "log 2 KB" in item[2]


def test_diagnostico_wal_grande_demais_falha(tmp_path):
    caminho = tmp_path / "d.db"
    conexao = banco.abrir(caminho)
    try:
        wal = Path(str(caminho) + "-wal")
        with open(wal, "r+b") as arquivo:
            arquivo.truncate(instalacao.WAL_MAXIMO_BYTES + 1)
        item = _item(_diagnosticar(conexao, 1000.0, caminho_log=tmp_path / "c.log"),
                     "Tamanho do banco e do log")
    finally:
        conexao.close()
    assert item[1] is False and "WAL" in item[2]


def test_diagnostico_espaco_livre(tmp_path):
    conexao = banco.abrir(tmp_path / "d.db")
    vistos = []

    def livre(caminho):
        vistos.append(caminho)
        return 3 * 2**30

    try:
        item = _item(_diagnosticar(conexao, 1000.0, espaco_livre=livre),
                     "Espaço livre no disco do banco")
        ok = _item(_diagnosticar(conexao, 1000.0), "Espaço livre no disco do banco")
    finally:
        conexao.close()
    assert item[1] is False and "3,0 GB" in item[2]
    assert ok[1] is True
    assert Path(vistos[0]) == tmp_path / "d.db"


def test_diagnostico_falha_de_um_item_novo_nao_derruba_os_outros(tmp_path):
    def livre_quebrado(_caminho):
        raise OSError("disco sumiu")

    conexao = banco.abrir(tmp_path / "d.db")
    try:
        itens = _diagnosticar(conexao, 1000.0, espaco_livre=livre_quebrado)
    finally:
        conexao.close()
    item = _item(itens, "Espaço livre no disco do banco")
    assert item[1] is False and "disco sumiu" in item[2]
    _item(itens, "Importação do SRUM")


def test_campo_sem_sensor_no_local_json_nao_falha_e_aparece_separado(tmp_path, monkeypatch):
    # Mini PC com grafico integrado: GPU e ventoinhas nunca tem valor. Sem
    # isto o `diagnostico` sairia com 1 para sempre e perderia o alarme.
    from mypc_monitor import campos, local

    arquivo = tmp_path / "local.json"
    arquivo.write_text('{"campos_sem_sensor": ["gpu_temp", "ventoinha_cpu_rpm"]}',
                       encoding="utf-8")
    monkeypatch.setattr(local, "ARQUIVO", arquivo)
    agora = 1_000_000_020.0
    cheia = {nome: 1.0 for nome in campos.NOMES}
    vazia = dict(cheia, gpu_temp=None, ventoinha_cpu_rpm=None)
    conexao = banco.abrir(tmp_path / "d.db")
    try:
        _gravar_seguidas(conexao, agora, [vazia] * 12)
        item = _item(_diagnosticar(conexao, agora), SENSORES)
    finally:
        conexao.close()
    assert item[1] is True
    assert "sem sensor nesta máquina: gpu_temp, ventoinha_cpu_rpm" in item[2]
    assert "sem valor nas últimas" not in item[2]


def test_campo_sem_sensor_nao_esconde_outro_campo_vazio(tmp_path, monkeypatch):
    from mypc_monitor import campos, local

    arquivo = tmp_path / "local.json"
    arquivo.write_text('{"campos_sem_sensor": ["gpu_temp"]}', encoding="utf-8")
    monkeypatch.setattr(local, "ARQUIVO", arquivo)
    agora = 1_000_000_020.0
    cheia = {nome: 1.0 for nome in campos.NOMES}
    vazia = dict(cheia, gpu_temp=None, cpu_temp=None)
    conexao = banco.abrir(tmp_path / "d.db")
    try:
        _gravar_seguidas(conexao, agora, [vazia] * 12)
        item = _item(_diagnosticar(conexao, agora), SENSORES)
    finally:
        conexao.close()
    assert item[1] is False
    assert "1 sem valor nas últimas 12 amostras: cpu_temp" in item[2]
