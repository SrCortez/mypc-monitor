import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from mypc_monitor.gui import estilo  # noqa: E402
from mypc_monitor.gui.componentes import LinhaValor, Pilulas  # noqa: E402


@pytest.fixture(scope="module")
def aplicacao():
    app = QApplication.instance() or QApplication([])
    yield app


def test_pilulas_tem_a_api_da_lista(aplicacao):
    p = Pilulas()
    p.addItem("6 horas", 21600)
    p.addItem("24 horas", 86400)
    assert p.count() == 2
    assert p.itemText(1) == "24 horas" and p.itemData(1) == 86400
    assert p.currentIndex() == 0
    vistos = []
    p.currentIndexChanged.connect(vistos.append)
    p.setCurrentIndex(1)
    assert p.currentIndex() == 1 and p.currentData() == 86400
    assert vistos == [1]
    p.setCurrentIndex(1)  # mesmo indice nao repete o sinal
    assert vistos == [1]


def test_clicar_na_pilula_escolhe(aplicacao):
    p = Pilulas()
    for texto in ("Hoje", "7 dias", "30 dias"):
        p.addItem(texto, texto)
    p.show()
    QTest.mouseClick(p.botao(2), Qt.MouseButton.LeftButton)
    assert p.currentIndex() == 2
    assert p.botao(2).isChecked() and not p.botao(0).isChecked()


def test_bloquear_sinais_vale_como_na_lista(aplicacao):
    p = Pilulas()
    p.addItem("a", 1)
    p.addItem("b", 2)
    vistos = []
    p.currentIndexChanged.connect(vistos.append)
    p.blockSignals(True)
    p.setCurrentIndex(1)
    p.blockSignals(False)
    assert vistos == [] and p.currentIndex() == 1


def test_linha_valor_guarda_o_texto_e_desenha_o_valor_a_direita(aplicacao):
    linha = LinhaValor()
    estilo.aplicar(linha)
    linha.resize(300, 24)
    linha.setText("claude   3,4 GB")
    assert linha.text() == "claude   3,4 GB"
    imagem = linha.grab().toImage()
    fundo = imagem.pixel(0, 0)  # canto vazio = cor do fundo, seja ela qual for
    colunas_com_tinta = [
        x for x in range(imagem.width())
        if any(imagem.pixel(x, y) != fundo for y in range(imagem.height()))
    ]
    # Nome a esquerda, valor colado na direita, vao no meio.
    assert colunas_com_tinta[0] < 20
    assert colunas_com_tinta[-1] > 300 - 20
    meio = [x for x in colunas_com_tinta if 120 <= x <= 180]
    assert meio == []


def test_cartao_numero_tem_faixa_na_cor(aplicacao):
    from mypc_monitor.gui.componentes import CartaoNumero
    c = CartaoNumero()
    estilo.aplicar(c)
    c.resize(200, 90)
    c.definir("Ligado", "10h00", "média 5h00 por dia", estilo.SERIES["cpu"])
    assert (c.titulo(), c.valor(), c.detalhe()) == ("LIGADO", "10h00", "média 5h00 por dia")
    imagem = c.grab().toImage()
    assert QColor(imagem.pixel(100, 0)).name() == estilo.SERIES["cpu"]


def test_pilulas_trocam_o_texto(aplicacao):
    p = Pilulas()
    p.addItem("Hoje")
    p.setItemText(0, "Ontem")
    assert p.itemText(0) == "Ontem" and p.botao(0).text() == "Ontem"
