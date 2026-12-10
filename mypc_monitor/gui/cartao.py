"""Cartao: numero grande, detalhe e mini-grafico dos ultimos segundos.

`texto_valor` e `texto_detalhe` existem para o teste poder ler o que esta na
tela sem abrir janela de verdade.
"""

import pyqtgraph as pg
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

TRACO = "—"
ALTURA_FAIXA = 2  # visual Cockpit: faixa no topo na cor da peca


def formatar_valor(valor, unidade):
    if valor is None:
        return TRACO
    if unidade == "%":
        # Abaixo de 1% o formato inteiro mostraria "0%" para algo medido acima
        # de zero -- a regra 1 ao contrario, comum na GPU por processo. Zero
        # exato continua "0%".
        if 0 < valor < 1:
            if round(valor, 1) == 0:
                return "<0,1%"
            return f"{valor:.1f}%".replace(".", ",")
        return f"{valor:.0f}%"
    if unidade == "MB":
        # A escala segue a magnitude. O cartao de VRAM fala em gigabytes, mas
        # a memoria POR PROCESSO costuma ser dezenas de MB -- converter sempre
        # para GB faria todo processo pequeno virar "0,0 GB", indistinguivel
        # de qualquer outro processo pequeno.
        if valor < 1024:
            return f"{valor:.0f} MB"
        return f"{valor / 1024:.1f} GB".replace(".", ",")
    if unidade == "KB/s":
        # Mesma regra de escala por magnitude da memoria por processo: 90 KB/s
        # nao pode virar "0,1 MB/s". E abaixo de 1 KB/s medido acima de zero
        # nao pode virar "0 KB/s" (regra 1 ao contrario).
        if 0 < valor < 1:
            return "<1 KB/s"
        if valor < 1024:
            return f"{valor:.0f} KB/s"
        return f"{valor / 1024:.1f} MB/s".replace(".", ",")
    return f"{valor:.0f} {unidade}"


def texto_tendencia(serie, unidade):
    """Quanto o valor andou desde o comeco da serie (o ultimo minuto na aba
    Ao vivo). So' para porcentagem, e so' com duas leituras de verdade: sem
    elas nao se afirma tendencia nenhuma."""
    if unidade != "%":
        return ""
    medidos = [v for v in serie if v is not None]
    if len(medidos) < 2:
        return ""
    delta = medidos[-1] - medidos[0]
    if abs(delta) < 1:
        return "estável no último minuto"
    seta = "▲" if delta > 0 else "▼"
    return f"{seta} {abs(delta):.0f} pts no último minuto"


class Cartao(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._titulo = QLabel("")
        self._valor = QLabel(TRACO)
        self._detalhe = QLabel("")
        self._tendencia = QLabel("")
        self._tendencia.setObjectName("detalhe")
        self._grafico = pg.PlotWidget()
        self._grafico.setBackground(None)
        # Sem caixa propria: o grafico fica direto sobre o cartao (maquete).
        self._grafico.setStyleSheet("background: transparent;")
        self._grafico.setFixedHeight(48)
        self._grafico.hideAxis("bottom")
        self._grafico.hideAxis("left")
        self._grafico.setMouseEnabled(x=False, y=False)
        self._grafico.setMenuEnabled(False)
        self._curva = self._grafico.plot([], [])
        self._cor = None

        self._titulo.setObjectName("titulo")
        self._valor.setObjectName("valor")
        self._detalhe.setObjectName("detalhe")

        leiaute = QVBoxLayout(self)
        leiaute.setSpacing(2)
        for widget in (self._titulo, self._valor, self._detalhe, self._tendencia,
                       self._grafico):
            leiaute.addWidget(widget)
        self._valor.setAlignment(Qt.AlignmentFlag.AlignLeft)

        self.setObjectName("cartao")
        # QWidget so pinta fundo vindo da folha com este atributo ligado.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        leiaute.setContentsMargins(14, 12, 14, 12)

    def atualizar(self, dados):
        self._titulo.setText(dados["titulo"].upper())
        self._valor.setText(formatar_valor(dados["valor"], dados["unidade"]))
        # Cockpit: a cor da peca vai na faixa e no grafico; o numero e' neutro.
        if self._cor != dados["cor"]:
            self._cor = dados["cor"]
            self.update()
        self._detalhe.setText(dados["detalhe"])
        tendencia = texto_tendencia(dados["serie"], dados["unidade"])
        self._tendencia.setText(tendencia)
        self._tendencia.setVisible(bool(tendencia))
        self._desenhar(dados["serie"], dados["cor"])

    def _desenhar(self, serie, cor):
        # Buraco e' desenhado como buraco: pyqtgraph interrompe a linha em NaN,
        # em vez de ligar uma reta por cima do periodo sem leitura.
        valores = [float("nan") if v is None else v for v in serie]
        preenchimento = QColor(cor)
        preenchimento.setAlpha(36)
        self._curva.setData(list(range(len(valores))), valores,
                            pen=pg.mkPen(cor, width=2), connect="finite",
                            fillLevel=0, brush=preenchimento)

    def paintEvent(self, evento):
        super().paintEvent(evento)
        if self._cor is None:
            return
        pintor = QPainter(self)
        pintor.fillRect(0, 0, self.width(), ALTURA_FAIXA, QColor(self._cor))
        pintor.end()

    def texto_valor(self):
        return self._valor.text()

    def texto_tendencia(self):
        return self._tendencia.text()

    def texto_detalhe(self):
        return self._detalhe.text()
