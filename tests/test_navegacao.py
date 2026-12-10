import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QEnterEvent  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QLabel  # noqa: E402

from mypc_monitor import preferencias  # noqa: E402
from mypc_monitor.gui import navegacao  # noqa: E402
from mypc_monitor.gui.navegacao import Navegacao  # noqa: E402


@pytest.fixture(scope="module")
def aplicacao():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def nav(aplicacao, tmp_path):
    n = Navegacao(caminho_preferencias=tmp_path / "p.json", animacao_ms=0,
                  atraso_abrir_ms=0, atraso_fechar_ms=0)
    for titulo in ("Ao vivo", "Hardware", "Histórico"):
        n.addTab(QLabel(titulo), titulo)
    n.resize(900, 600)
    n.show()
    QApplication.processEvents()
    yield n
    n.close()


def esperar():
    QTest.qWait(30)


def esperar_ate(condicao, prazo_ms):
    # O PyQt6 nao traz o QTest.qWaitFor: espera em passos curtos ate' a
    # condicao valer ou o prazo acabar.
    for _ in range(prazo_ms // 10):
        if condicao():
            return True
        QTest.qWait(10)
    return condicao()


def entrar(widget):
    centro = QPointF(widget.width() / 2, widget.height() / 2)
    QApplication.sendEvent(widget, QEnterEvent(centro, centro, centro))


def test_api_igual_a_das_abas(nav):
    assert nav.count() == 3
    assert [nav.tabText(i) for i in range(nav.count())] == ["Ao vivo", "Hardware", "Histórico"]
    assert nav.currentIndex() == 0
    vistos = []
    nav.currentChanged.connect(vistos.append)
    nav.setCurrentIndex(2)
    assert nav.currentIndex() == 2
    assert nav.currentWidget() is nav.widget(2)
    assert vistos == [2]


def test_clicar_no_item_troca_a_pagina(nav):
    QTest.mouseClick(nav.botao(1), Qt.MouseButton.LeftButton)
    assert nav.currentIndex() == 1
    assert nav.botao(1).isChecked() and not nav.botao(0).isChecked()


def test_comeca_recolhido_so_com_icones(nav):
    assert nav.menu.width() == navegacao.LARGURA_RECOLHIDA
    assert nav.botao(0).text() == ""
    assert nav.botao(0).toolTip() == "Ao vivo"


def test_passar_o_mouse_abre_por_cima_e_sair_recolhe(nav):
    conteudo_antes = nav.pilha.geometry()
    entrar(nav.menu)
    # Espera pela condicao, nao por um tempo fixo: com a maquina ocupada,
    # 30 ms as vezes nao bastavam (falhou 1 vez em varias rodadas).
    assert esperar_ate(lambda: nav.menu.width() == navegacao.LARGURA_ABERTA, 2000)
    assert nav.botao(0).text() == "Ao vivo"
    # Abre POR CIMA: o conteudo nao se mexe.
    assert nav.pilha.geometry() == conteudo_antes
    QApplication.sendEvent(nav.menu, QEvent(QEvent.Type.Leave))
    assert esperar_ate(lambda: nav.menu.width() == navegacao.LARGURA_RECOLHIDA, 2000)


def test_alfinete_fixa_aberto_empurra_o_conteudo_e_grava(nav, tmp_path):
    x_antes = nav.pilha.geometry().x()
    nav.alfinete.click()
    esperar()
    assert nav.menu.width() == navegacao.LARGURA_ABERTA
    assert nav.pilha.geometry().x() > x_antes
    QApplication.sendEvent(nav.menu, QEvent(QEvent.Type.Leave))
    esperar()
    assert nav.menu.width() == navegacao.LARGURA_ABERTA  # fixo nao recolhe
    assert preferencias.carregar(tmp_path / "p.json")["menu_fixo"] is True
    nav.alfinete.click()
    esperar()
    assert preferencias.carregar(tmp_path / "p.json")["menu_fixo"] is False


def test_abre_fixo_se_a_preferencia_diz(aplicacao, tmp_path):
    caminho = tmp_path / "p.json"
    preferencias.salvar({"menu_fixo": True}, caminho)
    n = Navegacao(caminho_preferencias=caminho, animacao_ms=0)
    n.addTab(QLabel("a"), "Ao vivo")
    n.resize(900, 600)
    n.show()
    QApplication.processEvents()
    try:
        assert n.menu.width() == navegacao.LARGURA_ABERTA
        assert n.alfinete.isChecked()
    finally:
        n.close()


def test_canto_guarda_o_widget(nav):
    canto = QLabel("x")
    nav.setCornerWidget(canto, Qt.Corner.TopRightCorner)
    assert nav.cornerWidget(Qt.Corner.TopRightCorner) is canto


def test_canto_some_recolhido_e_aparece_aberto(nav):
    # Achado na prova visual: posto depois da montagem, o canto ficava
    # visivel e cortado ("Ove") com o menu recolhido.
    canto = QLabel("Overlay")
    nav.setCornerWidget(canto, Qt.Corner.TopRightCorner)
    QApplication.processEvents()
    assert not canto.isVisible()
    entrar(nav.menu)
    esperar()
    assert canto.isVisible()


def test_cabecalho_mostra_titulo_e_subtitulo_da_pagina(aplicacao, tmp_path):
    n = Navegacao(caminho_preferencias=tmp_path / "p.json", animacao_ms=0)
    n.addTab(QLabel("a"), "Ao vivo", "Agora")
    n.addTab(QLabel("b"), "Sessões", "Ligado e em uso por dia")
    assert n.titulo_pagina.text() == "AO VIVO"
    assert n.subtitulo_pagina.text() == "Agora"
    n.setCurrentIndex(1)
    assert n.titulo_pagina.text() == "SESSÕES"
    assert n.subtitulo_pagina.text() == "Ligado e em uso por dia"
