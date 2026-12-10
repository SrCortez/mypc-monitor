"""Chave Overlay no canto da barra de abas da janela principal (02/11/2026)."""

import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from mypc_monitor.gui import overlay_preferencias  # noqa: E402
from mypc_monitor.gui.chave_overlay import INTERVALO_MS, ChaveOverlay  # noqa: E402


@pytest.fixture(scope="module")
def aplicacao():
    yield QApplication.instance() or QApplication([])


class Falsos:
    def __init__(self, aberto=False):
        self.aberto = aberto
        self.abertos = 0
        self.fechados = 0

    def abrir(self):
        self.abertos += 1
        self.aberto = True
        return True

    def fechar(self):
        self.fechados += 1
        self.aberto = False
        return True


def _chave(caminho, falsos):
    return ChaveOverlay(
        caminho_preferencias=caminho,
        esta_aberto=lambda: falsos.aberto,
        abrir=falsos.abrir,
        fechar=falsos.fechar,
    )


def test_comeca_desmarcada_sem_escolha_salva(aplicacao, tmp_path):
    chave = _chave(tmp_path / "o.json", Falsos())
    assert chave.isChecked() is False
    assert chave.text() == "Overlay"


def test_comeca_marcada_com_ligado_salvo(aplicacao, tmp_path):
    caminho = tmp_path / "o.json"
    overlay_preferencias.definir_ligado(True, caminho)
    falsos = Falsos(aberto=True)
    chave = _chave(caminho, falsos)
    assert chave.isChecked() is True
    assert falsos.abertos == 0  # so' mostrar o estado nao abre nada


def test_marcar_liga_e_abre(aplicacao, tmp_path):
    caminho = tmp_path / "o.json"
    falsos = Falsos()
    chave = _chave(caminho, falsos)
    chave.click()
    assert chave.isChecked() is True
    assert overlay_preferencias.ligado(caminho) is True
    assert falsos.abertos == 1


def test_desmarcar_desliga_e_pede_para_fechar(aplicacao, tmp_path):
    caminho = tmp_path / "o.json"
    overlay_preferencias.definir_ligado(True, caminho)
    falsos = Falsos(aberto=True)
    chave = _chave(caminho, falsos)
    chave.click()
    assert chave.isChecked() is False
    assert overlay_preferencias.ligado(caminho) is False
    assert falsos.fechados == 1


def test_sincronizar_pega_o_desligar_feito_pela_bandeja(aplicacao, tmp_path):
    # O dono desligou pelo menu da bandeja do overlay: a chave tem de
    # acompanhar sem abrir nem fechar nada.
    caminho = tmp_path / "o.json"
    overlay_preferencias.definir_ligado(True, caminho)
    falsos = Falsos(aberto=True)
    chave = _chave(caminho, falsos)
    overlay_preferencias.definir_ligado(False, caminho)
    chave.sincronizar()
    assert chave.isChecked() is False
    assert falsos.fechados == 0
    assert falsos.abertos == 0


def test_sincroniza_sozinha_com_timer(aplicacao, tmp_path):
    chave = _chave(tmp_path / "o.json", Falsos())
    assert chave._timer.isActive()
    assert chave._timer.interval() == INTERVALO_MS


def test_dica_explica_o_que_a_chave_faz(aplicacao, tmp_path):
    chave = _chave(tmp_path / "o.json", Falsos())
    assert "logon" in chave.toolTip()


def test_falha_ao_abrir_desmarca_e_avisa_na_dica(aplicacao, tmp_path):
    caminho = tmp_path / "o.json"
    falsos = Falsos()
    falsos.abrir = lambda: False
    chave = _chave(caminho, falsos)
    chave.click()
    assert chave.isChecked() is False
    assert overlay_preferencias.ligado(caminho) is False
    assert "Não consegui abrir o overlay" in chave.toolTip()


def test_janela_principal_mostra_a_chave_no_canto_das_abas(aplicacao):
    from mypc_monitor.gui.janela import Janela

    janela = Janela()
    try:
        canto = janela.centralWidget().cornerWidget(Qt.Corner.TopRightCorner)
        assert isinstance(canto, ChaveOverlay)
    finally:
        janela.close()
