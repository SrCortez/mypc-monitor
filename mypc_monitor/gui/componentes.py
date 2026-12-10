"""Pecas reaproveitadas do visual Cockpit (maquete escolhida em 09/12/2026).

- `Pilulas`: botoes de periodo lado a lado. Imita a parte do `QComboBox` que
  as abas usam (`addItem`, `count`, `itemText`, `itemData`, `currentIndex`,
  `currentData`, `setCurrentIndex`, `currentIndexChanged`), para trocar a
  lista pelas pilulas sem mudar quem as usa.
- `LinhaValor`: um `QLabel` "nome   valor" que desenha o nome a esquerda e
  o valor colado na direita. `text()` continua devolvendo o texto inteiro.
"""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (
    QButtonGroup, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from mypc_monitor.gui import estilo

SEPARADOR = "   "


class Pilulas(QWidget):
    currentIndexChanged = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._textos = []
        self._dados = []
        self._botoes = []
        self._atual = -1
        self._linha = QHBoxLayout(self)
        self._linha.setContentsMargins(0, 0, 0, 0)
        self._linha.setSpacing(6)
        self._grupo = QButtonGroup(self)
        self._grupo.setExclusive(True)
        self._grupo.idClicked.connect(self.setCurrentIndex)

    def addItem(self, texto, dado=None):
        indice = len(self._textos)
        self._textos.append(texto)
        self._dados.append(dado)
        botao = QPushButton(texto)
        botao.setObjectName("pilula")
        botao.setCheckable(True)
        botao.setCursor(Qt.CursorShape.PointingHandCursor)
        self._grupo.addButton(botao, indice)
        self._linha.addWidget(botao)
        self._botoes.append(botao)
        if self._atual < 0:
            self._atual = 0
            botao.setChecked(True)

    def count(self):
        return len(self._textos)

    def itemText(self, indice):
        return self._textos[indice]

    def setItemText(self, indice, texto):
        self._textos[indice] = texto
        self._botoes[indice].setText(texto)

    def itemData(self, indice):
        return self._dados[indice]

    def currentIndex(self):
        return self._atual

    def findData(self, dado):
        return self._dados.index(dado) if dado in self._dados else -1

    def currentText(self):
        return self._textos[self._atual] if self._atual >= 0 else ""

    def currentData(self):
        return self._dados[self._atual] if self._atual >= 0 else None

    def setCurrentIndex(self, indice):
        if not 0 <= indice < len(self._botoes):
            return
        self._botoes[indice].setChecked(True)
        if indice == self._atual:
            return
        self._atual = indice
        self.currentIndexChanged.emit(indice)

    def botao(self, indice):
        return self._botoes[indice]


class LinhaValor(QLabel):
    def paintEvent(self, evento):
        texto = self.text()
        if SEPARADOR not in texto:
            super().paintEvent(evento)
            return
        nome, valor = texto.rsplit(SEPARADOR, 1)
        nome = nome.strip()
        pintor = QPainter(self)
        pintor.setPen(QColor(estilo.TEXTO))
        area = self.contentsRect()
        metrica = self.fontMetrics()
        largura_valor = metrica.horizontalAdvance(valor)
        espaco_nome = max(0, area.width() - largura_valor - 12)
        nome = metrica.elidedText(nome, Qt.TextElideMode.ElideRight, espaco_nome)
        meio = Qt.AlignmentFlag.AlignVCenter
        pintor.drawText(area, Qt.AlignmentFlag.AlignLeft | meio, nome)
        pintor.drawText(area, Qt.AlignmentFlag.AlignRight | meio, valor)
        pintor.end()


class CartaoNumero(QWidget):
    """Cartao de resumo: rotulo, numero grande e uma linha de detalhe, com
    a faixa no topo na cor da peca (o mesmo desenho do `Cartao` da aba Ao
    vivo, sem mini-grafico)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("cartao")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._titulo = QLabel("")
        self._titulo.setObjectName("titulo")
        self._valor = QLabel("")
        self._valor.setObjectName("valor")
        self._detalhe = QLabel("")
        self._detalhe.setObjectName("detalhe")
        self._detalhe.setWordWrap(True)
        self._cor = None
        self._extra = QVBoxLayout()
        coluna = QVBoxLayout(self)
        coluna.setContentsMargins(14, 12, 14, 12)
        coluna.setSpacing(2)
        coluna.addWidget(self._titulo)
        coluna.addWidget(self._valor)
        coluna.addWidget(self._detalhe)
        coluna.addLayout(self._extra)

    def definir(self, titulo, valor, detalhe, cor):
        self._titulo.setText(titulo.upper())
        self._valor.setText(valor)
        self._detalhe.setText(detalhe)
        self._detalhe.setVisible(bool(detalhe))
        if cor != self._cor:
            self._cor = cor
            self.update()

    def acrescentar(self, widget):
        self._extra.addWidget(widget)

    def titulo(self):
        return self._titulo.text()

    def valor(self):
        return self._valor.text()

    def detalhe(self):
        return self._detalhe.text()

    def paintEvent(self, evento):
        super().paintEvent(evento)
        if self._cor is None:
            return
        pintor = QPainter(self)
        pintor.fillRect(0, 0, self.width(), 2, QColor(self._cor))
        pintor.end()
