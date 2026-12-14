"""Aba Ao vivo: um modelo, tres layouts.

Cartoes (padrao), medidores circulares e graficos grandes desenham o MESMO
ModeloAoVivo. Trocar de layout nao troca de fonte de dados -- so de widget.

Tem timer PROPRIO, ligado so' enquanto a aba esta visivel -- o mesmo padrao
da aba Hardware. Antes o timer era da janela e rodava sempre: com outra aba
na frente e com a janela minimizada, cada tique custava 24-55 ms no thread da
GUI (PDH com 511 contadores de GPU, psutil, HTTP ao LHM) para ninguem
(auditoria 3-gui M1, medido com a janela real). Minimizar a janela esconde a
aba (evento espontaneo do Qt), entao o mesmo `hideEvent` cobre os dois casos.
Ao voltar, o modelo descarta a serie: 60 amostras "seguidas" que emendam o
antes e o depois de uma hora escondida desenhariam uma linha que ninguem
mediu.
"""

import pyqtgraph as pg
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import (
    QComboBox, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget,
)

from mypc_monitor import preferencias
from mypc_monitor.gui.cartao import Cartao, formatar_valor
from mypc_monitor.gui.medidor import Medidor
from mypc_monitor.gui.modelo_ao_vivo import TOP_PROCESSOS_AO_VIVO, ModeloAoVivo
from mypc_monitor.gui.processos_painel import PainelProcessos

_ROTULOS = {
    "cartoes": "Cartões com mini-gráfico",
    "medidores": "Medidores circulares",
    "graficos": "Gráficos grandes",
}

INTERVALO_MS = 1000

_AVISO_SENSORES = (
    "LibreHardwareMonitor não está respondendo — temperaturas indisponíveis"
)


class AbaAoVivo(QWidget):
    def __init__(self, modelo=None, caminho_preferencias=None, parent=None):
        super().__init__(parent)
        self._modelo = modelo if modelo is not None else ModeloAoVivo()
        self._caminho_preferencias = caminho_preferencias
        self.layout_atual = preferencias.carregar(caminho_preferencias)["layout"]

        self._seletor = QComboBox()
        for nome in preferencias.LAYOUTS:
            self._seletor.addItem(_ROTULOS[nome], nome)
        self._seletor.setCurrentIndex(preferencias.LAYOUTS.index(self.layout_atual))
        self._seletor.currentIndexChanged.connect(self._ao_escolher)

        self._aviso = QLabel("")
        self._aviso.setObjectName("aviso")

        self._area = QWidget()
        self._processos = PainelProcessos(linhas=TOP_PROCESSOS_AO_VIVO)
        self._titulo_processos = QLabel("QUEM ESTÁ CONSUMINDO")
        self._titulo_processos.setObjectName("secao")

        topo = QHBoxLayout()
        topo.addWidget(self._aviso)
        topo.addStretch()
        topo.addWidget(self._seletor)

        raiz = QVBoxLayout(self)
        raiz.addLayout(topo)
        # Maquete Cockpit: os cartoes numa faixa compacta e os processos logo
        # abaixo; o espaco que sobra fica embaixo, nao esticando os cartoes.
        raiz.addWidget(self._area, 0)
        raiz.addSpacing(10)
        raiz.addWidget(self._titulo_processos, 0)
        raiz.addWidget(self._processos, 0)
        raiz.addStretch(1)

        self._widgets = []
        self._montar()

        self._timer = QTimer(self)
        self._timer.setInterval(INTERVALO_MS)
        self._timer.timeout.connect(self.atualizar)

    def showEvent(self, evento):
        super().showEvent(evento)
        retomar = getattr(self._modelo, "retomar", None)
        if retomar is not None:
            retomar()
        self.atualizar()
        self._timer.start()

    def hideEvent(self, evento):
        super().hideEvent(evento)
        self._timer.stop()

    def timer_ativo(self):
        return self._timer.isActive()

    def trocar_layout(self, nome):
        if nome not in preferencias.LAYOUTS or nome == self.layout_atual:
            return
        self.layout_atual = nome
        preferencias.salvar({"layout": nome}, self._caminho_preferencias)
        self._seletor.setCurrentIndex(preferencias.LAYOUTS.index(nome))
        self._montar()

    def fechar(self):
        self._timer.stop()
        fechar = getattr(self._modelo, "fechar", None)
        if fechar is not None:
            fechar()

    def atualizar(self):
        try:
            self._modelo.atualizar()
        except Exception as erro:
            self._aviso.setText(f"falha ao ler as fontes -- {erro}")
            return
        cartoes = self._modelo.cartoes()
        if self.layout_atual == "graficos":
            self._atualizar_graficos(cartoes)
        else:
            for widget, dados in zip(self._widgets, cartoes):
                widget.atualizar(dados)
        self._processos.atualizar(self._modelo.processos())
        self._aviso.setText(
            "" if self._modelo.sensores_disponiveis else _AVISO_SENSORES
        )

    def texto_aviso(self):
        return self._aviso.text()

    def _ao_escolher(self, indice):
        self.trocar_layout(self._seletor.itemData(indice))

    def _montar(self):
        # `deleteLater` so' apaga o widget quando o controle volta ao laco de
        # eventos -- ate' la' ele continua visivel na geometria antiga,
        # sobreposto ao layout novo. `hide()` some da tela na hora; o
        # `deleteLater` ainda cuida da liberacao de memoria depois.
        antigo = self._area.layout()
        if antigo is not None:
            while antigo.count():
                item = antigo.takeAt(0)
                widget = item.widget()
                if widget is not None:
                    widget.hide()
                    widget.deleteLater()
            QWidget().setLayout(antigo)
        self._widgets = []
        if self.layout_atual == "cartoes":
            self._montar_grade(Cartao, colunas=4)
        elif self.layout_atual == "medidores":
            self._montar_grade(Medidor, colunas=4)
        else:
            self._montar_graficos()

    def _montar_grade(self, classe, colunas):
        grade = QGridLayout(self._area)
        for indice in range(len(self._modelo.cartoes())):
            widget = classe()
            grade.addWidget(widget, indice // colunas, indice % colunas)
            self._widgets.append(widget)

    def _montar_graficos(self):
        caixa = QVBoxLayout(self._area)
        self._faixa = QLabel("")
        self._faixa.setObjectName("faixa")
        caixa.addWidget(self._faixa)
        self._plot = pg.PlotWidget()
        self._plot.setMouseEnabled(x=False, y=False)
        self._plot.setMenuEnabled(False)
        # Escala unica de 0-100: todas as curvas entram em PORCENTAGEM,
        # inclusive a VRAM, que o modelo mede em MB (ver `_atualizar_graficos`).
        self._plot.setYRange(0, 100)
        self._plot.getAxis("left").setLabel("%")
        # O eixo X seria o indice da amostra, que nao diz nada a quem olha.
        self._plot.hideAxis("bottom")
        self._plot.showGrid(y=True, alpha=0.15)
        caixa.addWidget(self._plot)
        self._curvas = {}

    def _atualizar_graficos(self, cartoes):
        partes = []
        for dados in cartoes:
            chave = dados["chave"]
            if chave not in self._curvas:
                self._curvas[chave] = self._plot.plot([], [])
            # `serie_fracao * 100`, e nao `serie`: a VRAM vem em MB, e 1086 MB
            # num eixo de 0-100 ficava inteira fora da area (auditoria 3-gui
            # I2, medido com o modelo real). Fracao `None` -- sem total da
            # placa, ou sem leitura -- vira NaN, buraco desenhado como buraco.
            valores = [
                float("nan") if f is None else f * 100.0
                for f in dados["serie_fracao"]
            ]
            self._curvas[chave].setData(
                list(range(len(valores))), valores,
                pen=pg.mkPen(dados["cor"], width=2), connect="finite",
            )
            texto = (
                f"{dados['titulo']} "
                f"{formatar_valor(dados['valor'], dados['unidade'])}"
            )
            # A curva desenha porcentagem; quem nao e' medido em % diz tambem
            # a porcentagem, senao "1,1 GB" nao explica a altura da linha.
            if dados["unidade"] != "%" and dados.get("fracao") is not None:
                texto = f"{texto} ({formatar_valor(dados['fracao'] * 100.0, '%')})"
            # Cada item na cor da sua curva: quatro curvas e um texto cinza
            # nao diziam qual linha era qual (armadilha "grafico com duas
            # cores e nenhuma legenda").
            partes.append(f'<span style="color:{dados["cor"]}">{texto}</span>')
        self._faixa.setText("   ·   ".join(partes))
