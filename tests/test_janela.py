"""A janela precisa abrir mesmo sem banco.

Antes do Plano 2, `monitor.py interface` funcionava com o disco `E:` fora do
ar -- a aba Ao vivo le os sensores direto, sem passar por SQLite. Com as duas
abas novas, `banco.abrir()` passou a rodar sem guarda dentro de
`Janela.__init__`, e a janela deixou de abrir justamente na hora em que o
disco e' o problema e se quer olhar a tela.
"""

import pytest

# importorskip TEM de vir antes de qualquer import que puxe PyQt6.
pytest.importorskip("PyQt6")

from PyQt6.QtGui import QCloseEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from mypc_monitor import banco  # noqa: E402
from mypc_monitor.gui.janela import Janela  # noqa: E402


@pytest.fixture(scope="module")
def aplicacao():
    app = QApplication.instance() or QApplication([])
    yield app


def test_a_janela_abre_com_as_seis_abas_quando_o_banco_responde(
    aplicacao, tmp_path, monkeypatch
):
    # O original guardado ANTES do monkeypatch: chamar `banco.abrir` de dentro
    # do substituto recairia nele mesmo, em recursao infinita.
    abrir_de_verdade = banco.abrir
    monkeypatch.setattr(
        banco, "abrir", lambda *a, **k: abrir_de_verdade(tmp_path / "teste.db")
    )
    janela = Janela()
    try:
        abas = janela.centralWidget()
        assert [abas.tabText(i) for i in range(abas.count())] == [
            "Ao vivo", "Hardware", "Histórico", "Sessões", "Programas", "Armazenamento"
        ]
    finally:
        janela.close()


def test_sem_armazenamento_no_local_json_a_aba_nao_existe(aplicacao, tmp_path, monkeypatch):
    from mypc_monitor import local

    arquivo = tmp_path / "local.json"
    arquivo.write_text('{"armazenamento": false}', encoding="utf-8")
    monkeypatch.setattr(local, "ARQUIVO", arquivo)
    abrir_de_verdade = banco.abrir
    monkeypatch.setattr(
        banco, "abrir", lambda *a, **k: abrir_de_verdade(tmp_path / "teste.db")
    )
    janela = Janela()
    try:
        abas = janela.centralWidget()
        assert [abas.tabText(i) for i in range(abas.count())] == [
            "Ao vivo", "Hardware", "Histórico", "Sessões", "Programas"
        ]
    finally:
        janela.close()


def test_a_janela_abre_so_com_ao_vivo_e_hardware_quando_o_banco_falha(
    aplicacao, monkeypatch
):
    def explodir(*args, **kwargs):
        raise OSError("unable to open database file")

    monkeypatch.setattr(banco, "abrir", explodir)
    janela = Janela()
    try:
        abas = janela.centralWidget()
        assert [abas.tabText(i) for i in range(abas.count())] == [
            "Ao vivo", "Hardware"
        ]
    finally:
        # `janela.close()` passa por dentro do laco de eventos do Qt, que so
        # IMPRIME o traceback de uma excecao levantada em `closeEvent` e a
        # engole -- isto aqui nao prova que fechar sem conexao nao explode.
        # Essa prova esta em
        # `test_fechar_sem_conexao_nao_levanta_attributeerror`, que chama
        # `closeEvent` direto.
        janela.close()


def test_fechar_sem_conexao_nao_levanta_attributeerror(aplicacao, monkeypatch):
    # Chamado DIRETO, nao via `janela.close()`: dentro do laco de eventos do
    # Qt uma excecao levantada em `closeEvent` so e' impressa no console e
    # engolida -- o teste acima passaria mesmo se a guarda
    # `_conexao is not None` fosse removida e `close()` explodisse com
    # AttributeError. Chamando o metodo direto a excecao propaga ate aqui de
    # verdade.
    def explodir(*args, **kwargs):
        raise OSError("unable to open database file")

    monkeypatch.setattr(banco, "abrir", explodir)
    janela = Janela()
    janela.closeEvent(QCloseEvent())  # sem conexao, nao pode levantar


def test_fechar_a_janela_para_o_timer_da_aba_hardware(
    aplicacao, tmp_path, monkeypatch
):
    abrir_de_verdade = banco.abrir
    monkeypatch.setattr(
        banco, "abrir", lambda *a, **k: abrir_de_verdade(tmp_path / "teste.db")
    )
    janela = Janela()
    fechar_original = janela._hardware.fechar
    chamadas = []

    def fechar_espiao():
        chamadas.append(True)
        fechar_original()

    monkeypatch.setattr(janela._hardware, "fechar", fechar_espiao)
    janela.closeEvent(QCloseEvent())
    assert len(chamadas) == 1


def test_trocar_de_aba_para_o_timer_da_aba_hardware(
    aplicacao, tmp_path, monkeypatch
):
    abrir_de_verdade = banco.abrir
    monkeypatch.setattr(
        banco, "abrir", lambda *a, **k: abrir_de_verdade(tmp_path / "teste.db")
    )
    janela = Janela()
    try:
        abas = janela.centralWidget()
        janela.show()
        assert janela._hardware.timer_ativo() is False  # Ao vivo a frente
        abas.setCurrentIndex(1)
        assert janela._hardware.timer_ativo() is True
        abas.setCurrentIndex(0)
        assert janela._hardware.timer_ativo() is False
    finally:
        janela.close()
