"""O programa empacotado (PyInstaller) nao tem `python.exe` nem `monitor.py`:
tudo que se chama de volta precisa chamar o proprio `.exe` com o subcomando."""

import sys
from pathlib import Path

import pytest

import monitor
from mypc_monitor import (congelado, importar_srum, instalacao, lhm, local,
                          versao)
from mypc_monitor.armazenamento import espaco, executor
from mypc_monitor.gui import overlay_controle


EXE = r"C:\Program Files\MyPC Monitor\MyPC Monitor.exe"


@pytest.fixture
def empacotado(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", EXE)


def test_nao_congelado_por_padrao():
    assert congelado.ativo() is False


def test_comando_do_fonte_usa_o_monitor_py():
    comando = congelado.comando("coletar")
    assert comando[0] == sys.executable
    assert Path(comando[1]).name == "monitor.py"
    assert Path(comando[1]).is_file()
    assert comando[2:] == ["coletar"]


def test_comando_congelado_e_o_exe_com_o_subcomando(empacotado):
    assert congelado.comando("varrer-discos", "--pedido", "7") == [
        EXE, "varrer-discos", "--pedido", "7"]


def test_varredura_chama_o_exe(empacotado):
    chamadas = []
    executor.lancar(7, popen=lambda c, **k: chamadas.append(c))
    assert chamadas == [[EXE, "varrer-discos", "--pedido", "7"]]


def test_srum_chama_o_exe(empacotado):
    chamadas = []
    importar_srum.lancar(popen=lambda c, **k: chamadas.append(c))
    assert chamadas == [[EXE, "importar-srum"]]


def test_overlay_chama_o_exe(empacotado):
    chamadas = []
    assert overlay_controle.abrir_processo(
        popen=lambda c, **k: chamadas.append((c, k))) is True
    comando, opcoes = chamadas[0]
    assert comando == [EXE, "overlay"]
    assert Path(opcoes["cwd"]) == Path(EXE).parent


def test_overlay_pede_ambiente_limpo_ao_bootloader(empacotado):
    """Um exe do PyInstaller que abre a si mesmo para um processo que VIVE
    MAIS que ele precisa de `PYINSTALLER_RESET_ENVIRONMENT=1`."""
    chamadas = []
    overlay_controle.abrir_processo(popen=lambda c, **k: chamadas.append(k))
    assert chamadas[0]["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_overlay_do_fonte_nao_mexe_no_ambiente():
    chamadas = []
    overlay_controle.abrir_processo(popen=lambda c, **k: chamadas.append(k))
    assert chamadas[0].get("env") is None


def _registrar(tmp_path, pastas_lhm):
    comandos = []

    def executar(comando):
        comandos.append(comando)
        return True, "ok"

    linhas = instalacao.registrar(
        executar=executar, verificar_elevacao=lambda: True,
        abrir_banco=lambda _c: None, ler_sensores=lambda: (None, "sem lhm"),
        pastas_lhm=pastas_lhm)
    criadas = {c[c.index("/TN") + 1]: c[c.index("/TR") + 1]
               for c in comandos if c[0] == "schtasks"}
    return linhas, criadas


def test_tarefa_do_coletor_aponta_para_o_exe(empacotado, tmp_path):
    _linhas, criadas = _registrar(tmp_path, [tmp_path])
    assert criadas[instalacao.NOME_TAREFA_COLETOR] == f'"{EXE}" coletar'


def test_tarefa_do_overlay_aponta_para_o_exe(empacotado, tmp_path):
    _linhas, criadas = _registrar(tmp_path, [tmp_path])
    assert criadas[instalacao.NOME_TAREFA_OVERLAY] == f'"{EXE}" overlay'


def test_congelado_nao_procura_nem_reclama_de_pythonw(empacotado, tmp_path):
    linhas, _criadas = _registrar(tmp_path, [tmp_path])
    assert not [l for l in linhas if l[0] == "pythonw.exe"]


def test_setup_configura_o_lhm_embutido(empacotado, tmp_path, monkeypatch):
    pasta = tmp_path / "LibreHardwareMonitor"
    pasta.mkdir()
    (pasta / lhm.EXE).write_bytes(b"MZ")
    monkeypatch.setattr(congelado, "pasta_do_programa", lambda: tmp_path)
    _linhas, criadas = _registrar(tmp_path, [tmp_path])
    assert criadas[instalacao.NOME_TAREFA_LHM] == f'"{pasta / lhm.EXE}"'
    config = (pasta / lhm.CONFIG).read_text(encoding="utf-8")
    assert 'key="runWebServer" value="true"' in config


def test_lhm_embutido_vem_antes_dos_outros(empacotado, tmp_path, monkeypatch):
    monkeypatch.setattr(congelado, "pasta_do_programa", lambda: tmp_path / "app")
    for base in (tmp_path / "app", tmp_path / "outro"):
        (base / "LibreHardwareMonitor").mkdir(parents=True)
        (base / "LibreHardwareMonitor" / lhm.EXE).write_bytes(b"MZ")
    monkeypatch.setattr(instalacao, "_PASTAS_PADRAO", (tmp_path / "outro",))
    assert instalacao.achar_lhm() == tmp_path / "app" / "LibreHardwareMonitor" / lhm.EXE


def test_local_json_congelado_fica_na_pasta_de_dados(empacotado):
    assert local.arquivo_padrao() == local.PASTA_PADRAO / "local.json"


def test_local_json_do_fonte_fica_na_raiz():
    assert local.arquivo_padrao() == Path(monitor.__file__).resolve().parent / "local.json"


def test_notificacao_congelada_usa_o_python_do_path(empacotado):
    assert espaco.python_com_console(
        EXE, achar=lambda _n: r"C:\py\python.exe") == r"C:\py\python.exe"


def test_notificacao_congelada_sem_python_devolve_erro(empacotado, tmp_path, monkeypatch):
    script = tmp_path / "notificar.py"
    script.write_text("", encoding="utf-8")
    monkeypatch.setattr(espaco.shutil, "which", lambda _n: None)

    def rodar(*_a, **_k):
        raise AssertionError("nao pode chamar o proprio exe como se fosse Python")

    falha = espaco.avisar_telegram(str(script), "oi", rodar=rodar)
    assert falha is not None and "Python" in falha


def test_versao_tem_tres_numeros():
    assert [p.isdigit() for p in versao.VERSAO.split(".")] == [True] * 3


def test_opcao_versao(capsys):
    with pytest.raises(SystemExit) as saida:
        monitor.main(["--version"])
    assert saida.value.code == 0
    assert versao.VERSAO in capsys.readouterr().out


def test_sem_subcomando_o_exe_abre_a_janela(empacotado, monkeypatch):
    chamadas = []
    monkeypatch.setattr(monitor, "cmd_interface", lambda args: chamadas.append(1) or 0)
    assert monitor.main([]) == 0
    assert chamadas == [1]


def test_sem_subcomando_o_fonte_continua_exigindo(capsys):
    with pytest.raises(SystemExit) as saida:
        monitor.main([])
    assert saida.value.code == 2
