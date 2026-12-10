import json
import time
from pathlib import Path

import pytest

from mypc_monitor import banco, instalacao

DADOS = Path(__file__).resolve().parent / "dados"


@pytest.fixture(autouse=True)
def _sem_tarefas_reais(monkeypatch):
    # Nenhum teste consulta o Agendador desta maquina sem querer: os itens de
    # diagnostico leem a captura real versionada.
    monkeypatch.setattr(
        instalacao, "ler_tarefas_agendadas",
        lambda: json.loads((DADOS / "tarefas-capturadas.json").read_text(encoding="utf-8")),
    )


def test_comando_pede_privilegio_mais_alto():
    comando = instalacao.comando_registrar_tarefa(
        "MyPC Monitor - Coletor", r"C:\Python312\python.exe", "monitor.py coletar"
    )
    assert "/RL" in comando
    assert "HIGHEST" in comando


def test_comando_dispara_no_logon():
    comando = instalacao.comando_registrar_tarefa("N", "exe.exe", "")
    assert "ONLOGON" in comando


def test_comando_embrulha_executavel_e_argumentos_juntos():
    comando = instalacao.comando_registrar_tarefa(
        "N", r"C:\Program Files\x\y.exe", "monitor.py coletar"
    )
    inteiro = " ".join(comando)
    assert r"C:\Program Files\x\y.exe" in inteiro
    assert "monitor.py coletar" in inteiro


def test_achar_lhm_encontra_o_executavel(tmp_path):
    pasta = tmp_path / "LibreHardwareMonitor"
    pasta.mkdir()
    alvo = pasta / "LibreHardwareMonitor.exe"
    alvo.write_text("", encoding="utf-8")
    assert instalacao.achar_lhm(pastas=[tmp_path]) == alvo


def test_achar_lhm_devolve_none_quando_nao_ha(tmp_path):
    assert instalacao.achar_lhm(pastas=[tmp_path]) is None


def test_diagnostico_aponta_sensores_fora(tmp_path):
    conexao = banco.abrir(tmp_path / "d.db")
    try:
        itens = instalacao.diagnosticar(
            conexao=conexao,
            ler_sensores=lambda: (None, "recusada"),
            relogio=lambda: 1000.0,
        )
    finally:
        conexao.close()
    # Filtrar por "LibreHardwareMonitor" casaria com DOIS itens -- "instalado"
    # e "respondendo" -- e o [0] pegaria sempre o primeiro, que nao e' o que
    # este teste verifica. Numa maquina sem o LHM instalado o teste passaria
    # por acidente, checando a coisa errada.
    respondendo = [i for i in itens if "respondendo" in i[0].lower()][0]
    assert respondendo[1] is False


def test_diagnostico_aponta_banco_sem_amostra_recente(tmp_path):
    conexao = banco.abrir(tmp_path / "d.db")
    try:
        banco.gravar(conexao, 0.0, {"cpu_uso": 1.0})
        itens = instalacao.diagnosticar(
            conexao=conexao,
            ler_sensores=lambda: ({"cpu_temp": 60.0}, ""),
            relogio=lambda: 1_000_000.0,
        )
    finally:
        conexao.close()
    ultima = [i for i in itens if "amostra" in i[0].lower()][0]
    assert ultima[1] is False


def test_diagnostico_aprova_amostra_recente(tmp_path):
    conexao = banco.abrir(tmp_path / "d.db")
    agora = time.time()
    try:
        banco.gravar(conexao, agora - 3, {"cpu_uso": 1.0})
        itens = instalacao.diagnosticar(
            conexao=conexao,
            ler_sensores=lambda: ({"cpu_temp": 60.0}, ""),
            relogio=lambda: agora,
        )
    finally:
        conexao.close()
    ultima = [i for i in itens if "amostra" in i[0].lower()][0]
    assert ultima[1] is True


def test_diagnostico_mostra_as_ultimas_linhas_do_log(tmp_path):
    conexao = banco.abrir(tmp_path / "d.db")
    caminho_log = tmp_path / "coletor.log"
    caminho_log.write_text("linha 1\nlinha 2\nlinha 3\n", encoding="utf-8")
    try:
        itens = instalacao.diagnosticar(
            conexao=conexao,
            ler_sensores=lambda: ({"cpu_temp": 60.0}, ""),
            relogio=lambda: time.time(),
            caminho_log=caminho_log,
        )
    finally:
        conexao.close()
    item_log = [i for i in itens if "log" in i[0].lower()][0]
    assert item_log[1] is True
    assert "linha 3" in item_log[2]


def _executar_espiao(chamadas):
    def executar(comando):
        chamadas.append(comando)
        return True, "registrada"
    return executar


def test_registrar_usa_pythonw_quando_existe(tmp_path):
    pasta = tmp_path / "python312"
    pasta.mkdir()
    python_exe = pasta / "python.exe"
    pythonw_exe = pasta / "pythonw.exe"
    python_exe.write_text("", encoding="utf-8")
    pythonw_exe.write_text("", encoding="utf-8")

    chamadas = []
    resultados = instalacao.registrar(
        executavel_python=str(python_exe),
        raiz=tmp_path,
        executar=_executar_espiao(chamadas),
        verificar_elevacao=lambda: True,
        abrir_banco=lambda _caminho: None,
        ler_sensores=lambda: ({"cpu_temp": 1.0}, ""),
    )
    comando_coletor = chamadas[0]
    inteiro = " ".join(comando_coletor)
    assert str(pythonw_exe) in inteiro
    assert str(python_exe) not in inteiro
    do_coletor = [item for item in resultados if item[0] == instalacao.NOME_TAREFA_COLETOR]
    assert len(do_coletor) >= 1  # all() sobre lista vazia e' verdade vacua
    assert all(item[1] for item in do_coletor)


def test_registrar_cai_no_executavel_original_quando_falta_pythonw(tmp_path):
    pasta = tmp_path / "python312"
    pasta.mkdir()
    python_exe = pasta / "python.exe"
    python_exe.write_text("", encoding="utf-8")

    chamadas = []
    resultados = instalacao.registrar(
        executavel_python=str(python_exe),
        raiz=tmp_path,
        executar=_executar_espiao(chamadas),
        verificar_elevacao=lambda: True,
        abrir_banco=lambda _caminho: None,
        ler_sensores=lambda: ({"cpu_temp": 1.0}, ""),
    )
    comando_coletor = chamadas[0]
    assert str(python_exe) in " ".join(comando_coletor)
    aviso = [item for item in resultados if "pythonw" in item[0].lower()][0]
    assert aviso[1] is False


def test_registrar_sem_elevacao_nao_chama_schtasks_e_orienta(tmp_path):
    chamadas = []
    resultados = instalacao.registrar(
        executavel_python=str(tmp_path / "python.exe"),
        raiz=tmp_path,
        executar=_executar_espiao(chamadas),
        verificar_elevacao=lambda: False,
        abrir_banco=lambda _caminho: None,
        ler_sensores=lambda: ({"cpu_temp": 1.0}, ""),
    )
    assert chamadas == []  # schtasks nunca foi chamado
    for nome in (instalacao.NOME_TAREFA_COLETOR, instalacao.NOME_TAREFA_LHM):
        item = [r for r in resultados if r[0] == nome][0]
        assert item[1] is False
        assert "administrador" in item[2].lower()


def test_registrar_cria_o_banco(tmp_path):
    chamado = {}

    def abrir_banco_falso(caminho):
        chamado["caminho"] = caminho
        return object()

    resultados = instalacao.registrar(
        executavel_python=str(tmp_path / "python.exe"),
        raiz=tmp_path,
        executar=_executar_espiao([]),
        verificar_elevacao=lambda: True,
        abrir_banco=abrir_banco_falso,
        ler_sensores=lambda: ({"cpu_temp": 1.0}, ""),
        caminho_db=tmp_path / "monitor.db",
    )
    item_banco = [r for r in resultados if "banco" in r[0].lower()][0]
    assert item_banco[1] is True
    assert chamado["caminho"] == tmp_path / "monitor.db"


def test_registrar_reporta_falha_ao_criar_o_banco(tmp_path):
    def abrir_banco_quebrado(_caminho):
        raise OSError("disco cheio")

    resultados = instalacao.registrar(
        executavel_python=str(tmp_path / "python.exe"),
        raiz=tmp_path,
        executar=_executar_espiao([]),
        verificar_elevacao=lambda: True,
        abrir_banco=abrir_banco_quebrado,
        ler_sensores=lambda: ({"cpu_temp": 1.0}, ""),
    )
    item_banco = [r for r in resultados if "banco" in r[0].lower()][0]
    assert item_banco[1] is False
    assert "disco cheio" in item_banco[2]


def test_registrar_confere_lhm_respondendo_na_porta(tmp_path):
    resultados = instalacao.registrar(
        executavel_python=str(tmp_path / "python.exe"),
        raiz=tmp_path,
        executar=_executar_espiao([]),
        verificar_elevacao=lambda: True,
        abrir_banco=lambda _caminho: None,
        ler_sensores=lambda: (None, "conexao recusada"),
    )
    item_porta = [r for r in resultados if "respondendo" in r[0].lower()][0]
    assert item_porta[1] is False
    assert "recusada" in item_porta[2]


def test_diagnostico_avisa_quando_o_log_nao_existe(tmp_path):
    conexao = banco.abrir(tmp_path / "d.db")
    try:
        itens = instalacao.diagnosticar(
            conexao=conexao,
            ler_sensores=lambda: ({"cpu_temp": 60.0}, ""),
            relogio=lambda: time.time(),
            caminho_log=tmp_path / "nao-existe.log",
        )
    finally:
        conexao.close()
    item_log = [i for i in itens if "log" in i[0].lower()][0]
    assert item_log[1] is False


def test_item_srum_nunca_rodou():
    nome, ok, detalhe = instalacao.item_srum(None, 1000.0)
    assert (nome, ok, detalhe) == ("Importação do SRUM", False, "nunca rodou")


def test_item_srum_quarentena_mostra_etapa_e_motivo():
    ultima = {"inicio": 900.0, "fim": 901.0, "estado": "quarentena",
              "etapa": "extrair", "motivo": "sem privilégio de administrador", "horas": None}
    _nome, ok, detalhe = instalacao.item_srum(ultima, 1000.0)
    assert ok is False
    assert "extrair" in detalhe and "sem privilégio de administrador" in detalhe


def test_item_srum_ok_recente_e_ok_velho():
    ultima = {"inicio": 1000.0, "fim": 1020.0, "estado": "ok",
              "etapa": None, "motivo": None, "horas": 1440}
    assert instalacao.item_srum(ultima, 1000.0 + 3600)[1] is True
    assert "1440" in instalacao.item_srum(ultima, 1000.0 + 3600)[2]
    assert instalacao.item_srum(ultima, 1000.0 + 3 * 86400)[1] is False


def test_diagnostico_inclui_o_item_do_srum(tmp_path):
    conexao = banco.abrir(tmp_path / "d.db")
    try:
        itens = instalacao.diagnosticar(
            conexao=conexao, ler_sensores=lambda: ({"cpu_temp": 60.0}, ""),
            relogio=lambda: 1000.0,
        )
    finally:
        conexao.close()
    assert [i for i in itens if i[0] == "Importação do SRUM"] == [
        ("Importação do SRUM", False, "nunca rodou")
    ]


def test_item_srum_rodando_recente_e_ok_e_rodando_velho_e_falha():
    ultima = {"inicio": 1000.0, "fim": None, "estado": "rodando", "etapa": None, "motivo": None, "horas": None}
    assert instalacao.item_srum(ultima, 1000.0 + 60)[1] is True
    nome, ok, detalhe = instalacao.item_srum(ultima, 1000.0 + 3600)
    assert ok is False and "morreu" in detalhe


def test_comando_sem_limite_de_tempo_zera_o_limite_da_tarefa():
    # `schtasks /Create` nao tem opcao de limite de execucao, e sem o elemento
    # `ExecutionTimeLimit` o Agendador aplica o padrao de 72 h (medido nesta
    # maquina em 19/09/2026: `PT72H` nas duas tarefas). `PT0S` e' "sem limite".
    comando = instalacao.comando_sem_limite_de_tempo("MyPC Monitor - Coletor")
    assert comando[0].lower().startswith("powershell")
    inteiro = " ".join(comando)
    assert "MyPC Monitor - Coletor" in inteiro
    assert "ExecutionTimeLimit" in inteiro
    assert "PT0S" in inteiro
    assert "Set-ScheduledTask" in inteiro


def _comandos_de_limite(chamadas):
    return [c for c in chamadas if "PT0S" in " ".join(c)]


def test_registrar_tira_o_limite_de_72h_das_tres_tarefas(tmp_path):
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
    limites = _comandos_de_limite(chamadas)
    assert len(limites) == 3
    nomes = " ".join(" ".join(c) for c in limites)
    assert instalacao.NOME_TAREFA_COLETOR in nomes
    assert instalacao.NOME_TAREFA_LHM in nomes
    assert instalacao.NOME_TAREFA_OVERLAY in nomes
    itens = [r for r in resultados if "limite" in r[0].lower()]
    assert len(itens) == 3
    assert all(item[1] is True for item in itens)


def test_limite_e_aplicado_depois_da_criacao_da_tarefa(tmp_path):
    # `Set-ScheduledTask` numa tarefa que ainda nao existe falharia.
    chamadas = []
    instalacao.registrar(
        executavel_python=str(tmp_path / "python.exe"),
        raiz=tmp_path,
        executar=_executar_espiao(chamadas),
        verificar_elevacao=lambda: True,
        abrir_banco=lambda _caminho: None,
        ler_sensores=lambda: ({"cpu_temp": 1.0}, ""),
        pastas_lhm=[],
    )
    assert chamadas[0][:2] == ["schtasks", "/Create"]
    assert "PT0S" in " ".join(chamadas[1])


def test_falha_no_limite_aparece_sozinha_e_nao_esconde_a_criacao(tmp_path):
    # A tarefa FOI criada; so' o limite falhou. Uma unica linha "falhou" para
    # as duas coisas mandaria o usuario recriar o que ja existe.
    def executar(comando):
        if "PT0S" in " ".join(comando):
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
    criacao = [r for r in resultados if r[0] == instalacao.NOME_TAREFA_COLETOR][0]
    limite = [r for r in resultados if "limite" in r[0].lower()][0]
    assert criacao[1] is True
    assert limite[1] is False
    assert "acesso negado" in limite[2]


def test_tarefa_que_nao_foi_criada_nao_ganha_comando_de_limite(tmp_path):
    def executar(comando):
        return False, "ERRO: Acesso negado"

    chamadas = []

    def espiao(comando):
        chamadas.append(comando)
        return executar(comando)

    instalacao.registrar(
        executavel_python=str(tmp_path / "python.exe"),
        raiz=tmp_path,
        executar=espiao,
        verificar_elevacao=lambda: True,
        abrir_banco=lambda _caminho: None,
        ler_sensores=lambda: ({"cpu_temp": 1.0}, ""),
        pastas_lhm=[],
    )
    assert _comandos_de_limite(chamadas) == []


def test_sem_lhm_instalado_coletor_e_overlay_ganham_limite_mas_nao_o_lhm(tmp_path):
    # O nome antigo ("so' a tarefa do coletor") ficou errado depois que a
    # terceira tarefa (overlay) passou a existir: sem LHM instalado, DUAS
    # tarefas ganham o limite -- coletor e overlay --, so' o LHM (que nem foi
    # criado) fica de fora.
    chamadas = []
    instalacao.registrar(
        executavel_python=str(tmp_path / "python.exe"),
        raiz=tmp_path,
        executar=_executar_espiao(chamadas),
        verificar_elevacao=lambda: True,
        abrir_banco=lambda _caminho: None,
        ler_sensores=lambda: ({"cpu_temp": 1.0}, ""),
        pastas_lhm=[],
    )
    limites = _comandos_de_limite(chamadas)
    assert len(limites) == 2
    nomes_limites = " ".join(" ".join(c) for c in limites)
    assert instalacao.NOME_TAREFA_COLETOR in nomes_limites
    assert any(instalacao.NOME_TAREFA_OVERLAY in " ".join(c) for c in limites)
    assert instalacao.NOME_TAREFA_LHM not in nomes_limites


def test_registrar_inclui_a_tarefa_do_overlay(tmp_path):
    chamadas = []
    resultados = instalacao.registrar(
        executavel_python=str(tmp_path / "python.exe"),
        raiz=tmp_path,
        executar=_executar_espiao(chamadas),
        verificar_elevacao=lambda: True,
        abrir_banco=lambda _caminho: None,
        ler_sensores=lambda: ({"cpu_temp": 1.0}, ""),
    )
    nomes = [item[0] for item in resultados]
    assert instalacao.NOME_TAREFA_OVERLAY in nomes
    comando_overlay = [c for c in chamadas if instalacao.NOME_TAREFA_OVERLAY in c][0]
    # Substring solta ("overlay" em qualquer lugar da string inteira) passaria
    # ate' com o subcomando errado (ex. "overlay" so' no NOME_TAREFA, que ja
    # esta' garantido acima) -- conferir o valor exato do argumento `/TR`,
    # que e' o que de fato decide o que a tarefa agendada roda.
    esperado_tr = f'"{tmp_path / "python.exe"}" "{tmp_path / "monitor.py"}" overlay'
    assert comando_overlay[comando_overlay.index("/TR") + 1] == esperado_tr
    assert esperado_tr.endswith(" overlay")


def test_tarefa_do_overlay_tambem_ganha_o_limite_de_tempo(tmp_path):
    chamadas = []
    resultados = instalacao.registrar(
        executavel_python=str(tmp_path / "python.exe"),
        raiz=tmp_path,
        executar=_executar_espiao(chamadas),
        verificar_elevacao=lambda: True,
        abrir_banco=lambda _caminho: None,
        ler_sensores=lambda: ({"cpu_temp": 1.0}, ""),
    )
    nomes = [item[0] for item in resultados]
    assert f"{instalacao.NOME_TAREFA_OVERLAY} (limite de tempo)" in nomes


def test_overlay_sem_elevacao_tambem_e_orientado(tmp_path):
    resultados = instalacao.registrar(
        executavel_python=str(tmp_path / "python.exe"),
        raiz=tmp_path,
        executar=_executar_espiao([]),
        verificar_elevacao=lambda: False,
        abrir_banco=lambda _caminho: None,
        ler_sensores=lambda: ({"cpu_temp": 1.0}, ""),
    )
    item = [r for r in resultados if r[0] == instalacao.NOME_TAREFA_OVERLAY][0]
    assert item[1] is False
    assert "administrador" in item[2].lower()


def test_desinstalar_remove_as_tres_tarefas():
    comandos = []
    resultado = instalacao.desinstalar(executar=lambda c: (comandos.append(c), (True, "ok"))[1],
                                       verificar_elevacao=lambda: True)
    assert [c[-1] for c in comandos] == list(instalacao.NOMES_TAREFAS)
    assert all(c[:3] == ["schtasks", "/Delete", "/F"] for c in comandos)
    assert all(ok for _n, ok, _d in resultado)


def test_desinstalar_sem_admin_nao_executa_nada():
    comandos = []
    resultado = instalacao.desinstalar(executar=lambda c: comandos.append(c),
                                       verificar_elevacao=lambda: False)
    assert comandos == []
    assert not any(ok for _n, ok, _d in resultado)
