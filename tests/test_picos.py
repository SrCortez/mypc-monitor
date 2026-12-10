import subprocess
import sys
import time

from mypc_monitor import picos
from mypc_monitor.picos import GatilhoDePico, alvo_do_script, descrever_processo


def test_alvo_python_com_segredo_devolve_so_o_nome():
    assert alvo_do_script(
        ["python.exe", "C:\\x\\receptor.py", "--token", "sk-SEGREDO"]) == "receptor.py"


def test_alvo_node_com_barra_normal():
    assert alvo_do_script(["node", "C:/a/b/index.js"]) == "index.js"


def test_alvo_sem_script_e_none():
    assert alvo_do_script(["ffmpeg", "-i", "entrada.mp4", "saida.mp4"]) is None
    assert alvo_do_script(["python", "-c", "import os"]) is None
    assert alvo_do_script(["python", "--chave=sk-1.py"]) is None
    assert alvo_do_script([]) is None


def test_alvo_valor_de_opcao_nao_vaza():
    assert alvo_do_script(["python", "--token", "sk-abc.py", "script.py"]) is None
    assert alvo_do_script(["python", "-X", "sk-abc.py", "script.py"]) is None


def test_alvo_opcao_sem_valor_e_tolerada():
    assert alvo_do_script(["python", "-u", "receptor.py"]) == "receptor.py"
    assert alvo_do_script(["python", "-u", "-B", "receptor.py"]) == "receptor.py"


def test_alvo_url_com_query_nao_vaza():
    # Revisao do ramo, 17/10/2026: o nome depois da ultima barra de uma URL
    # levava a query junto -- token e senha gravados no banco.
    assert alvo_do_script(
        ["chrome.exe", "https://exemplo.com/baixar?token=sk-SEGREDO&f=x.js"]) is None
    assert alvo_do_script(["notepad.exe", "https://h/x?senha=abc.ps1"]) is None


def test_alvo_com_caractere_fora_de_nome_de_arquivo_e_none():
    assert alvo_do_script(["python", "C:\\x\\a?senha=1.py"]) is None
    assert alvo_do_script(["python", "C:\\x\\a=b.py"]) is None
    assert alvo_do_script(["python", "C:\\x\\a&b.py"]) is None
    assert alvo_do_script(["python", "C:\\x\\meu script-1.0_v2.py"]) == "meu script-1.0_v2.py"


def test_alvo_longo_e_cortado_em_80():
    alvo = alvo_do_script(["python", "a" * 117 + ".py"])
    assert alvo is not None and len(alvo) == picos.TAMANHO_MAXIMO_ALVO == 80


def test_gatilho_motivos():
    assert GatilhoDePico().decidir(1000.0, 90.0, None) == 1
    assert GatilhoDePico().decidir(1000.0, 89.9, None) == 0
    assert GatilhoDePico().decidir(1000.0, None, 90.0) == 2
    assert GatilhoDePico().decidir(1000.0, 95.0, 91.0) == 3
    assert GatilhoDePico().decidir(1000.0, None, None) == 0


def test_gatilho_intervalo_minimo():
    g = GatilhoDePico()
    assert g.decidir(1000.0, 95.0, None) == 1
    assert g.decidir(1010.0, 95.0, None) == 0
    assert g.decidir(1015.0, 95.0, None) == 1


def test_chamada_sem_motivo_nao_consome_intervalo():
    g = GatilhoDePico()
    assert g.decidir(1000.0, 10.0, None) == 0
    assert g.decidir(1001.0, 95.0, None) == 1


def test_teto_diario_e_zera_no_dia_seguinte():
    g = GatilhoDePico(teto_diario=3, intervalo_s=0)
    t = time.mktime((2026, 10, 17, 12, 0, 0, 0, 0, -1))
    assert [g.decidir(t + i, 95.0, None) for i in range(3)] == [1, 1, 1]
    assert g.teto_atingido is False
    assert g.decidir(t + 3, 95.0, None) == 0
    assert g.teto_atingido is True
    amanha = t + 86400
    assert g.decidir(amanha, 95.0, None) == 1
    assert g.teto_atingido is False


def test_descrever_processo_morto_devolve_none_none():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    assert descrever_processo(proc.pid) == (None, None)


def test_descrever_processo_proprio_pai_sem_exe():
    import os
    pai, _alvo = descrever_processo(os.getpid())
    assert isinstance(pai, str)
    assert not pai.lower().endswith(".exe")


def test_descrever_processo_sem_pai_e_sem_acesso_devolve_none_none(monkeypatch):
    class ProcessoFalso:
        def __init__(self, _pid):
            pass

        def parent(self):
            return None

        def cmdline(self):
            raise picos.psutil.AccessDenied(pid=123)

    monkeypatch.setattr(picos.psutil, "Process", ProcessoFalso)
    assert descrever_processo(123) == (None, None)


def test_segredo_na_linha_de_comando_nao_vaza(tmp_path):
    script = tmp_path / "dormir.py"
    script.write_text("import time; time.sleep(20)\n", encoding="utf-8")
    proc = subprocess.Popen([sys.executable, str(script), "sk-ant-SEGREDO"])
    try:
        time.sleep(0.5)
        resultado = descrever_processo(proc.pid)
        assert resultado[1] == "dormir.py"
        assert all("SEGREDO" not in str(item) for item in resultado)
    finally:
        proc.kill()
        proc.wait()


def _foto(**extra):
    foto = {
        "timestamp": 1_000_000_020.0, "motivo": 3,
        "cpu_uso": 96.6, "cpu_temp": 94.4, "cpu_sem_dono": 70.1,
        "processos": [
            {"nome": "chrome", "pid": 1234, "pai": "explorer", "cpu": 30.5, "alvo": None},
            {"nome": "python", "pid": 99, "pai": None, "cpu": 12.0, "alvo": "receptor.py"},
        ],
    }
    foto.update(extra)
    return foto


def test_formatar_mostra_valores_com_virgula_e_processos():
    texto = picos.formatar([_foto()], 24)
    assert "96,6%" in texto
    assert "94,4 °C" in texto
    assert "70,1%" in texto
    assert "chrome:1234" in texto
    assert "(pai explorer)" in texto
    assert "receptor.py" in texto


def test_formatar_ausente_e_traco_e_zero_e_zero():
    texto = picos.formatar([_foto(cpu_sem_dono=None, cpu_temp=0.0)], 24)
    assert "—" in texto
    assert "0,0 °C" in texto


def test_formatar_lista_vazia():
    assert picos.formatar([], 24) == "Nenhum pico nas últimas 24 horas."
