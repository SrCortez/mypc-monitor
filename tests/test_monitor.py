import subprocess
import sys
from pathlib import Path

import pytest

import monitor
from mypc_monitor import banco


class ParaOLaco(Exception):
    pass


RAIZ = Path(__file__).resolve().parent.parent
DETACHED_PROCESS = 0x00000008  # sem console, sys.stdout/stderr ficam None


@pytest.fixture(autouse=True)
def _isolar_da_maquina(monkeypatch):
    """Trava propria por teste (com o coletor de producao rodando a versao com
    trava, o nome padrao estaria TOMADO nesta maquina e `cmd_coletar` sairia
    cedo) e nenhuma consulta as tarefas agendadas reais."""
    import uuid

    from mypc_monitor import instalacao, instancia

    monkeypatch.setattr(instancia, "NOME_MUTEX", f"Local\\MyPCMonitorTeste-{uuid.uuid4().hex}")
    monkeypatch.setattr(instalacao, "ler_tarefas_agendadas", lambda: [])


def test_monitor_carrega_sob_pythonw_sem_console(tmp_path):
    """Reproduz o bug real: a tarefa agendada roda `pythonw.exe`, que nao tem
    console -- sob ele `sys.stdout`/`sys.stderr` sao `None`, e as duas
    primeiras linhas de monitor.py chamavam `.reconfigure()` neles direto,
    derrubando o processo com AttributeError antes de qualquer log existir.

    Este teste sobe um `pythonw.exe` de verdade, sem console (via
    DETACHED_PROCESS), e prova que so' importar `monitor` nao quebra mais.
    Nao usar `capture_output`/pipes aqui: dar um cano a stdout/stderr daria a
    eles um handle valido e o teste passaria sem reproduzir o cenario real.
    """
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.exists():
        pytest.skip("pythonw.exe nao encontrado")

    marcador = tmp_path / "ok.txt"
    codigo = (
        "import monitor, pathlib, sys; "
        f"pathlib.Path(r'{marcador}').write_text(repr(sys.stdout))"
    )
    concluido = subprocess.run(
        [str(pythonw), "-c", codigo], cwd=str(RAIZ), creationflags=DETACHED_PROCESS
    )

    assert concluido.returncode == 0
    assert marcador.exists()
    # Prova que o teste testa o que promete: sem console, sys.stdout E' None.
    assert marcador.read_text() == "None"


def test_cmd_coletar_manda_aviso_para_o_log_e_para_stderr(tmp_path, monkeypatch, capsys):
    caminho_db = tmp_path / "teste.db"
    caminho_log = tmp_path / "coletor.log"

    class ColetorFalso:
        def __init__(self, _conexao, avisar=None, lancar_importacao_srum=None,
                     armazenamento=None):
            self._avisar = avisar

        def rodar(self, intervalo_s=5.0):
            self._avisar("aviso de teste")
            raise ParaOLaco()

    monkeypatch.setattr("mypc_monitor.coletor.Coletor", ColetorFalso)

    args = monitor.argparse.Namespace(db=str(caminho_db), log=str(caminho_log), intervalo=5.0)
    try:
        monitor.cmd_coletar(args)
    except ParaOLaco:
        pass

    erro = capsys.readouterr().err
    assert "aviso de teste" in erro
    assert "aviso de teste" in caminho_log.read_text(encoding="utf-8")


def test_cmd_diagnostico_repassa_o_caminho_do_log(tmp_path, capsys):
    caminho_db = tmp_path / "teste.db"
    caminho_log = tmp_path / "coletor.log"
    caminho_log.write_text("linha unica\n", encoding="utf-8")
    conexao = banco.abrir(caminho_db)
    conexao.close()

    args = monitor.argparse.Namespace(db=str(caminho_db), log=str(caminho_log))
    monitor.cmd_diagnostico(args)

    saida = capsys.readouterr().out
    assert "linha unica" in saida


def test_notificar_em_segundo_plano_volta_sem_esperar_o_telegram():
    import threading

    solto = threading.Event()
    entrou = threading.Event()
    chamadas = []

    def telegram_lento(script, texto):
        chamadas.append((script, texto))
        entrou.set()
        solto.wait(10)
        return "falhou"

    avisos = []
    fio = monitor._notificar_em_segundo_plano(
        "oi", avisos.append, lambda: {"notificar": {"script": "n.py"}}, telegram_lento)
    try:
        assert entrou.wait(5)
        assert fio.is_alive() and fio.daemon
        assert avisos == []
    finally:
        solto.set()
    fio.join(5)
    assert chamadas == [("n.py", "oi")]
    assert any("Telegram falhou" in a for a in avisos)


def test_notificar_em_segundo_plano_sem_script_avisa_e_nao_lanca():
    avisos = []

    def sem_regras():
        raise OSError("sem E:")

    fio = monitor._notificar_em_segundo_plano("oi", avisos.append, sem_regras, lambda s, t: None)
    fio.join(5)
    assert any("sem script" in a and "sem E:" in a for a in avisos)


def test_notificar_em_segundo_plano_devolve_o_resultado_ao_alerta():
    """O AlertaEspaco so' grava 'avisado' depois do sucesso: precisa da resposta."""
    respostas = []
    fio = monitor._notificar_em_segundo_plano(
        "oi", [].append, lambda: {"notificar": {"script": "n.py"}}, lambda s, t: None,
        ao_terminar=respostas.append)
    fio.join(5)
    assert respostas == [None]

    respostas = []
    fio = monitor._notificar_em_segundo_plano(
        "oi", [].append, lambda: {"notificar": {"script": "n.py"}}, lambda s, t: "sem rede",
        ao_terminar=respostas.append)
    fio.join(5)
    assert respostas == ["sem rede"]


def test_notificar_em_segundo_plano_sem_script_tambem_responde_falha():
    respostas = []

    def sem_regras():
        raise OSError("sem E:")

    fio = monitor._notificar_em_segundo_plano("oi", [].append, sem_regras, lambda s, t: None,
                                              ao_terminar=respostas.append)
    fio.join(5)
    assert len(respostas) == 1 and "sem E:" in respostas[0]


def test_notificar_em_segundo_plano_com_telegram_que_explode_responde_falha():
    respostas = []

    def explode(_s, _t):
        raise RuntimeError("boom")

    fio = monitor._notificar_em_segundo_plano(
        "oi", [].append, lambda: {"notificar": {"script": "n.py"}}, explode,
        ao_terminar=respostas.append)
    fio.join(5)
    assert len(respostas) == 1 and "boom" in respostas[0]


def test_varrer_discos_com_excecao_marca_o_pedido_com_erro(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from mypc_monitor.armazenamento import executor, historico

    caminho_db = tmp_path / "m.db"
    con = banco.abrir(caminho_db)
    historico.criar_tabelas(con)
    pid = historico.pedir(con, 1_000_000_000.0, "botao")
    historico.marcar(con, pid, "rodando", 1_000_000_001.0)
    con.close()

    def quebra(pedido, caminho_db=None):
        raise RuntimeError("cedo demais")

    monkeypatch.setattr(executor, "executar", quebra)
    codigo = monitor.cmd_varrer_discos(SimpleNamespace(pedido=pid, db=str(caminho_db)))
    assert codigo == 1
    con = banco.abrir(caminho_db)
    try:
        pedido = historico.ultimo_pedido(con)
    finally:
        con.close()
    assert pedido["estado"] == "com_erro"
    assert pedido["erro"] == "RuntimeError: cedo demais"


def test_picos_lista_a_foto_do_banco(tmp_path, capsys):
    import time

    caminho_db = tmp_path / "teste.db"
    conexao = banco.abrir(caminho_db)
    banco.gravar_pico(conexao, time.time() - 60, {
        "motivo": 1, "cpu_uso": 95.0, "cpu_temp": None, "cpu_sem_dono": 10.0,
        "processos": [{"nome": "ffmpeg", "pid": 7, "pai": None, "cpu": 50.0, "alvo": None}],
    })
    conexao.close()

    assert monitor.main(["picos", "--db", str(caminho_db)]) == 0
    assert "ffmpeg:7" in capsys.readouterr().out


def test_picos_banco_inexistente_devolve_1_e_nao_cria_o_arquivo(tmp_path, capsys):
    caminho_db = tmp_path / "nao-existe.db"

    assert monitor.main(["picos", "--db", str(caminho_db)]) == 1
    assert not caminho_db.exists()
    assert capsys.readouterr().err != ""


class _ColetorEspiao:
    criados = []

    def __init__(self, _conexao, avisar=None, lancar_importacao_srum=None,
                 armazenamento=None):
        _ColetorEspiao.criados.append(self)

    def rodar(self, intervalo_s=5.0):
        return None


def _args_coletar(tmp_path):
    return monitor.argparse.Namespace(
        db=str(tmp_path / "teste.db"), log=str(tmp_path / "coletor.log"), intervalo=5.0)


def test_cmd_coletar_sai_com_0_se_outro_coletor_tem_a_trava(tmp_path, monkeypatch):
    from mypc_monitor import instancia

    _ColetorEspiao.criados = []
    monkeypatch.setattr("mypc_monitor.coletor.Coletor", _ColetorEspiao)
    # Sem console, como na tarefa agendada: nenhum print pode acontecer.
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    trava = instancia.tomar()
    try:
        codigo = monitor.cmd_coletar(_args_coletar(tmp_path))
    finally:
        instancia.soltar(trava)
    assert codigo == 0
    assert _ColetorEspiao.criados == []
    assert not (tmp_path / "teste.db").exists()
    linhas = (tmp_path / "coletor.log").read_text(encoding="utf-8").splitlines()
    assert len(linhas) == 1
    assert "outro coletor" in linhas[0]


def test_cmd_coletar_solta_a_trava_ao_terminar(tmp_path, monkeypatch):
    from mypc_monitor import instancia

    monkeypatch.setattr("mypc_monitor.coletor.Coletor", _ColetorEspiao)
    assert monitor.cmd_coletar(_args_coletar(tmp_path)) == 0
    assert instancia.coletor_rodando() is False


def test_cmd_coletar_tenta_abrir_o_banco_de_novo_e_avisa_uma_vez(tmp_path, monkeypatch):
    from mypc_monitor import banco as modulo_banco

    _ColetorEspiao.criados = []
    monkeypatch.setattr("mypc_monitor.coletor.Coletor", _ColetorEspiao)
    abrir_de_verdade = modulo_banco.abrir
    tentativas = []

    def abrir_na_terceira(caminho=None):
        tentativas.append(caminho)
        if len(tentativas) < 3:
            raise OSError("E: nao esta pronto")
        return abrir_de_verdade(caminho)

    esperas = []
    monkeypatch.setattr(modulo_banco, "abrir", abrir_na_terceira)
    monkeypatch.setattr(monitor, "_dormir", esperas.append)

    assert monitor.cmd_coletar(_args_coletar(tmp_path)) == 0
    assert len(tentativas) == 3
    assert esperas == [monitor.INTERVALO_BANCO_S] * 2
    assert len(_ColetorEspiao.criados) == 1
    texto = (tmp_path / "coletor.log").read_text(encoding="utf-8")
    assert texto.count("nao consegui abrir o banco") == 1
    assert "E: nao esta pronto" in texto
    assert texto.count("abri o banco") == 1


def test_cmd_coletar_desiste_do_banco_depois_de_10_minutos(tmp_path, monkeypatch):
    from mypc_monitor import banco as modulo_banco

    _ColetorEspiao.criados = []
    monkeypatch.setattr("mypc_monitor.coletor.Coletor", _ColetorEspiao)
    tentativas = []

    def nunca(caminho=None):
        tentativas.append(caminho)
        raise OSError("disco sumiu")

    esperas = []
    monkeypatch.setattr(modulo_banco, "abrir", nunca)
    monkeypatch.setattr(monitor, "_dormir", esperas.append)

    assert monitor.cmd_coletar(_args_coletar(tmp_path)) == 1
    assert monitor.INTERVALO_BANCO_S == 10
    assert monitor.ESPERA_BANCO_S == 600
    assert sum(esperas) == 600
    assert len(tentativas) == 61  # a primeira + uma a cada 10 s por 10 min
    assert _ColetorEspiao.criados == []
    texto = (tmp_path / "coletor.log").read_text(encoding="utf-8")
    assert texto.count("nao consegui abrir o banco") == 1
    assert texto.count("desisti") == 1


def test_diagnostico_com_falha_devolve_1_e_nao_cria_o_banco(tmp_path, capsys):
    caminho_db = tmp_path / "nao-existe.db"
    codigo = monitor.main(["diagnostico", "--db", str(caminho_db),
                           "--log", str(tmp_path / "c.log")])
    assert codigo == 1
    assert not caminho_db.exists()
    assert "[FALHOU] Banco acessivel" in capsys.readouterr().out


def test_diagnostico_todo_ok_devolve_0(monkeypatch, capsys):
    from mypc_monitor import instalacao

    monkeypatch.setattr(instalacao, "diagnosticar",
                        lambda caminho_db=None, caminho_log=None: [("A", True, "x"), ("B", True, "y")])
    assert monitor.main(["diagnostico"]) == 0
    monkeypatch.setattr(instalacao, "diagnosticar",
                        lambda caminho_db=None, caminho_log=None: [("A", True, "x"), ("B", False, "y")])
    assert monitor.main(["diagnostico"]) == 1


def test_cmd_coletar_que_ja_desistiu_nao_repete_o_par_de_avisos(tmp_path, monkeypatch):
    # Erro permanente no banco: o gatilho de 5 min sobe um coletor novo a cada
    # vez, e cada um desistiria de novo -- duas linhas iguais por ~15 min.
    from mypc_monitor import banco as modulo_banco

    _ColetorEspiao.criados = []
    monkeypatch.setattr("mypc_monitor.coletor.Coletor", _ColetorEspiao)
    monkeypatch.setattr(monitor, "_dormir", lambda _s: None)
    abrir_de_verdade = modulo_banco.abrir

    def nunca(caminho=None):
        raise OSError("banco corrompido")

    monkeypatch.setattr(modulo_banco, "abrir", nunca)
    args = _args_coletar(tmp_path)
    assert monitor.cmd_coletar(args) == 1
    caminho_log = tmp_path / "coletor.log"
    depois_da_primeira = caminho_log.read_text(encoding="utf-8")
    assert depois_da_primeira.count("nao consegui abrir o banco") == 1
    assert depois_da_primeira.count("desisti") == 1

    assert monitor.cmd_coletar(args) == 1
    assert caminho_log.read_text(encoding="utf-8") == depois_da_primeira

    # A transicao de volta continua avisada.
    monkeypatch.setattr(modulo_banco, "abrir", abrir_de_verdade)
    assert monitor.cmd_coletar(args) == 0
    assert len(_ColetorEspiao.criados) == 1
    texto = caminho_log.read_text(encoding="utf-8")
    assert texto.count("abri o banco depois de 1 tentativas") == 1
    assert texto.count("desisti") == 1
