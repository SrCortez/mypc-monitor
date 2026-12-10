"""Atalhos com o mesmo AppUserModelID do processo (02/11/2026).

A janela se identifica como `SrCortez.MyPCMonitor` (`monitor.py::
_identificar_na_barra_de_tarefas`) e entrega o icone certo ao Windows (medido:
WM_GETICON devolve os dois tamanhos), mas a barra de tarefas mostrava o icone
generico de app: os atalhos nao tinham essa identidade, e o shell nao tinha de
onde tirar o icone do grupo. Os testes criam atalhos de verdade no tmp_path e
leem de volta pelo proprio Windows.
"""

from mypc_monitor import atalhos

APP_ID = "SrCortez.MyPCMonitor"


def test_atalho_ganha_alvo_argumentos_icone_e_app_id(tmp_path):
    lnk = tmp_path / "MyPC Monitor.lnk"
    icone = tmp_path / "icone.ico"
    icone.write_bytes(b"")
    atalhos.criar(
        lnk, alvo=r"C:\Windows\System32\notepad.exe", argumentos="monitor.py interface",
        pasta=str(tmp_path), icone=str(icone), app_id=APP_ID,
    )
    lido = atalhos.ler(lnk)
    assert lido["alvo"].lower() == r"c:\windows\system32\notepad.exe"
    assert lido["argumentos"] == "monitor.py interface"
    assert lido["pasta"] == str(tmp_path)
    assert lido["icone"].lower().startswith(str(icone).lower())
    assert lido["app_id"] == APP_ID


def test_atalho_sem_app_id_le_none(tmp_path):
    lnk = tmp_path / "sem.lnk"
    atalhos.criar(
        lnk, alvo=r"C:\Windows\System32\notepad.exe", argumentos="",
        pasta=str(tmp_path), icone="", app_id=None,
    )
    assert atalhos.ler(lnk)["app_id"] is None


def test_recriar_sobre_atalho_existente_troca_o_app_id(tmp_path):
    lnk = tmp_path / "x.lnk"
    for app_id in ("Primeiro.Id", APP_ID):
        atalhos.criar(
            lnk, alvo=r"C:\Windows\System32\notepad.exe", argumentos="",
            pasta=str(tmp_path), icone="", app_id=app_id,
        )
    assert atalhos.ler(lnk)["app_id"] == APP_ID


def test_app_id_dos_atalhos_e_o_mesmo_do_processo(monkeypatch):
    import ctypes

    import monitor

    pedidos = []

    class Shell32:
        def SetCurrentProcessExplicitAppUserModelID(self, valor):
            pedidos.append(valor)

    class Windll:
        shell32 = Shell32()

    monkeypatch.setattr(ctypes, "windll", Windll())
    monitor._identificar_na_barra_de_tarefas()
    assert pedidos == [atalhos.APP_ID] == [APP_ID]


# --- atalho fixado na barra de tarefas (02/12/2026) ---------------------------


def test_gravar_app_id_so_mexe_na_identidade(tmp_path):
    # Fixar copia o atalho: o de antes da correcao ficou sem identidade, e a
    # janela abria um segundo icone ao lado do fixado.
    lnk = tmp_path / "fixado.lnk"
    atalhos.criar(
        lnk, alvo=r"C:\Windows\System32\notepad.exe", argumentos="monitor.py interface",
        pasta=str(tmp_path), icone="", app_id=None,
    )
    antes = atalhos.ler(lnk)
    atalhos.gravar_app_id(lnk)
    assert antes["app_id"] is None
    assert atalhos.ler(lnk) == {**antes, "app_id": APP_ID}


def test_ferramenta_corrige_o_fixado_so_se_ele_existir(tmp_path, monkeypatch):
    from ferramentas import criar_atalhos

    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert criar_atalhos.corrigir_fixado() is None
    fixado = criar_atalhos.fixado()
    assert not fixado.exists()  # fixar e' escolha do dono, nunca da ferramenta
    fixado.parent.mkdir(parents=True)
    atalhos.criar(
        fixado, alvo=r"C:\Windows\System32\notepad.exe", argumentos="",
        pasta=str(tmp_path), icone="", app_id=None,
    )
    assert criar_atalhos.corrigir_fixado() == fixado
    assert atalhos.ler(fixado)["app_id"] == APP_ID
