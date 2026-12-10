"""Medidor circular: arco de 0 a 100% com o numero no centro.

Alternativa de layout ao Cartao; consome o mesmo dict de ModeloAoVivo.cartoes.
"""

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from mypc_monitor.gui.cartao import TRACO, formatar_valor

_INICIO_GRAUS = 225
_EXTENSAO_GRAUS = -270


class Medidor(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._dados = None
        self.setMinimumSize(120, 120)

    def atualizar(self, dados):
        self._dados = dados
        self.update()

    def texto_valor(self):
        if self._dados is None:
            return TRACO
        return formatar_valor(self._dados["valor"], self._dados["unidade"])

    def _area(self):
        """Quadrada e centralizada: usar largura e altura direto deixava o
        arco eliptico num widget mais largo que alto."""
        lado = min(self.width(), self.height()) - 20
        return QRectF(
            (self.width() - lado) / 2, (self.height() - lado) / 2, lado, lado
        )

    def paintEvent(self, _evento):
        # Sem dados ainda, desenha o arco de fundo e o traco -- nao sai da
        # funcao. O Cartao ja mostra "—" antes do primeiro tick; um medidor em
        # branco quebraria a paridade entre dois layouts do MESMO modelo.
        from mypc_monitor.gui import estilo

        pintor = QPainter(self)
        pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = self._area()

        pintor.setPen(QPen(QColor(estilo.BORDA), 9, cap=Qt.PenCapStyle.RoundCap))
        pintor.drawArc(area, _INICIO_GRAUS * 16, _EXTENSAO_GRAUS * 16)

        fracao = None if self._dados is None else self._dados.get("fracao")
        if fracao is not None:
            fracao = max(0.0, min(1.0, fracao))
            pintor.setPen(
                QPen(QColor(self._dados["cor"]), 9, cap=Qt.PenCapStyle.RoundCap)
            )
            pintor.drawArc(
                area, _INICIO_GRAUS * 16, int(_EXTENSAO_GRAUS * fracao) * 16
            )

        fonte = pintor.font()
        fonte.setPointSize(16)
        fonte.setBold(True)
        pintor.setFont(fonte)
        pintor.setPen(QColor(estilo.TEXTO))
        pintor.drawText(area, Qt.AlignmentFlag.AlignCenter, self.texto_valor())

        # Sem isto os quatro medidores (CPU/GPU/Memoria/VRAM) ficam identicos
        # na tela -- so' o arco e o numero, sem dizer de qual dado se trata
        # cada um. Mesma cor/peso do titulo do Cartao (QLabel#titulo), para
        # os dois layouts do mesmo modelo terem a mesma linguagem visual.
        titulo = self.texto_titulo()
        if titulo:
            fonte_titulo = pintor.font()
            fonte_titulo.setPointSize(9)
            fonte_titulo.setBold(True)
            pintor.setFont(fonte_titulo)
            pintor.setPen(QColor(estilo.TEXTO_FRACO))
            faixa_titulo = QRectF(area.x(), area.y() + area.height() * 0.24,
                                   area.width(), area.height() * 0.2)
            pintor.drawText(faixa_titulo, Qt.AlignmentFlag.AlignCenter, titulo)

        pintor.end()

    def texto_titulo(self):
        if self._dados is None:
            return ""
        return self._dados.get("titulo", "").upper()
