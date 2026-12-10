"""Menu lateral da janela (visual Cockpit, escolhido pelo dono em 09/12/2026).

Recolhido, mostra so' os icones. Com o cursor em cima, abre POR CIMA do
conteudo, com icone e nome; sai o cursor, recolhe. O alfinete no topo fixa o
menu aberto -- ai' ele empurra o conteudo -- e a escolha fica em
`preferencias.json` (`menu_fixo`).

A API imita a parte do `QTabWidget` que a janela e os testes usam (`addTab`,
`count`, `tabText`, `widget`, `currentIndex`, `setCurrentIndex`,
`currentChanged`, `setCornerWidget`/`cornerWidget`): trocar as abas do topo
pelo menu nao muda quem as usa.

Os atrasos de abrir e fechar existem para o menu nao piscar quando o cursor
so' cruza a borda a caminho de outro lugar.
"""

from PyQt6.QtCore import QByteArray, QSize, Qt, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QStackedWidget,
    QVBoxLayout, QWidget,
)

from mypc_monitor import preferencias
from mypc_monitor.gui import estilo

LARGURA_RECOLHIDA = 56
LARGURA_ABERTA = 210

# Tracos SVG 24x24 (desenho proprio). A chave e' o titulo da aba.
_ICONES = {
    "Ao vivo": '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
    "Hardware": '<rect x="6" y="6" width="12" height="12" rx="2"/>'
                '<path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
    "Histórico": '<path d="M3 3v18h18"/><path d="M7 14l4-4 3 3 5-6"/>',
    "Sessões": '<rect x="3" y="4" width="18" height="17" rx="2"/><path d="M3 9h18M8 2v4M16 2v4"/>',
    "Programas": '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/>'
                 '<rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    "Armazenamento": '<ellipse cx="12" cy="6" rx="8" ry="3"/>'
                     '<path d="M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
}
_ICONE_GENERICO = '<circle cx="12" cy="12" r="7"/>'
_ALFINETE = '<path d="M9 3h6l-1 6 4 4H6l4-4zM12 13v8"/>'


def icone(tracos, cor, tamanho=20):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           f'stroke="{cor}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
           f'{tracos}</svg>')
    renderizador = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    resultado = QIcon()
    for escala in (1, 2):
        imagem = QPixmap(tamanho * escala, tamanho * escala)
        imagem.fill(Qt.GlobalColor.transparent)
        pintor = QPainter(imagem)
        renderizador.render(pintor)
        pintor.end()
        imagem.setDevicePixelRatio(escala)
        resultado.addPixmap(imagem)
    return resultado


class _Menu(QFrame):
    """O painel do menu: so' repassa entrada e saida do cursor."""

    entrou = pyqtSignal()
    saiu = pyqtSignal()

    def enterEvent(self, evento):
        self.entrou.emit()
        super().enterEvent(evento)

    def leaveEvent(self, evento):
        self.saiu.emit()
        super().leaveEvent(evento)


class Navegacao(QWidget):
    currentChanged = pyqtSignal(int)

    def __init__(self, parent=None, caminho_preferencias=None, animacao_ms=160,
                 atraso_abrir_ms=120, atraso_fechar_ms=250):
        super().__init__(parent)
        self._caminho_preferencias = caminho_preferencias
        self._titulos = []
        self._botoes = []
        self._cantos = {}

        # O conteudo fica a direita de um espaco com a largura do menu
        # RECOLHIDO (ou aberto, se fixo); o menu em si nao entra no layout --
        # e' posicionado a mao, por cima, para poder abrir sem empurrar nada.
        self._reserva = QWidget()
        self._reserva.setFixedWidth(LARGURA_RECOLHIDA)
        self.pilha = QStackedWidget()
        # Cabecalho da pagina (maquete Cockpit): titulo em caixa alta e uma
        # linha dizendo o que a pagina mostra.
        self.titulo_pagina = QLabel("")
        self.titulo_pagina.setObjectName("tituloPagina")
        self.subtitulo_pagina = QLabel("")
        self.subtitulo_pagina.setObjectName("subtituloPagina")
        self._subtitulos = []
        direita = QVBoxLayout()
        direita.setContentsMargins(18, 14, 18, 0)
        direita.setSpacing(2)
        direita.addWidget(self.titulo_pagina)
        direita.addWidget(self.subtitulo_pagina)
        direita.addSpacing(8)
        direita.addWidget(self.pilha, 1)
        externo = QHBoxLayout(self)
        externo.setContentsMargins(0, 0, 0, 0)
        externo.setSpacing(0)
        externo.addWidget(self._reserva)
        externo.addLayout(direita, 1)

        self.menu = _Menu(self)
        self.menu.setObjectName("menu")
        coluna = QVBoxLayout(self.menu)
        coluna.setContentsMargins(8, 10, 8, 10)
        coluna.setSpacing(2)
        topo = QHBoxLayout()
        topo.setContentsMargins(4, 0, 0, 10)
        self._marca = QLabel()
        self._marca.setObjectName("marca")
        topo.addWidget(self._marca, 1)
        self.alfinete = QPushButton()
        self.alfinete.setObjectName("alfinete")
        self.alfinete.setCheckable(True)
        self.alfinete.setToolTip("Fixar o menu aberto")
        self.alfinete.setIconSize(QSize(16, 16))
        self.alfinete.setFixedSize(26, 26)
        self.alfinete.toggled.connect(self._ao_alfinetar)
        topo.addWidget(self.alfinete)
        coluna.addLayout(topo)
        self._itens = QVBoxLayout()
        self._itens.setSpacing(2)
        coluna.addLayout(self._itens)
        coluna.addStretch(1)
        self._rodape = QVBoxLayout()
        coluna.addLayout(self._rodape)
        self._grupo = QButtonGroup(self)
        self._grupo.setExclusive(True)
        self._grupo.idClicked.connect(self.setCurrentIndex)

        self._largura = LARGURA_RECOLHIDA
        self._animacao = QVariantAnimation(self)
        self._animacao.setDuration(animacao_ms)
        self._animacao.valueChanged.connect(self._aplicar_largura)
        self._timer_abrir = QTimer(self, singleShot=True, interval=atraso_abrir_ms)
        self._timer_abrir.timeout.connect(lambda: self._animar_para(LARGURA_ABERTA))
        self._timer_fechar = QTimer(self, singleShot=True, interval=atraso_fechar_ms)
        self._timer_fechar.timeout.connect(self._recolher_se_solto)
        self.menu.entrou.connect(self._ao_entrar)
        self.menu.saiu.connect(self._ao_sair)

        fixo = preferencias.carregar(caminho_preferencias)["menu_fixo"]
        self.alfinete.blockSignals(True)
        self.alfinete.setChecked(fixo)
        self.alfinete.blockSignals(False)
        self._atualizar_alfinete()
        if fixo:
            self._reserva.setFixedWidth(LARGURA_ABERTA)
            self._aplicar_largura(LARGURA_ABERTA)
        else:
            self._aplicar_largura(LARGURA_RECOLHIDA)

    # ----- API das abas -----
    def addTab(self, widget, titulo, subtitulo=""):
        indice = len(self._titulos)
        self._titulos.append(titulo)
        self._subtitulos.append(subtitulo)
        self.pilha.addWidget(widget)
        botao = QPushButton()
        botao.setObjectName("itemMenu")
        botao.setCheckable(True)
        botao.setToolTip(titulo)
        botao.setIcon(icone(_ICONES.get(titulo, _ICONE_GENERICO), estilo.TEXTO_FRACO))
        botao.setIconSize(QSize(20, 20))
        botao.setCursor(Qt.CursorShape.PointingHandCursor)
        self._grupo.addButton(botao, indice)
        self._itens.addWidget(botao)
        self._botoes.append(botao)
        if indice == 0:
            botao.setChecked(True)
            self._mostrar_cabecalho(0)
        self._atualizar_textos()
        return indice

    def count(self):
        return len(self._titulos)

    def tabText(self, indice):
        return self._titulos[indice]

    def widget(self, indice):
        return self.pilha.widget(indice)

    def currentIndex(self):
        return self.pilha.currentIndex()

    def currentWidget(self):
        return self.pilha.currentWidget()

    def setCurrentIndex(self, indice):
        if indice == self.pilha.currentIndex():
            self._botoes[indice].setChecked(True)
            return
        self.pilha.setCurrentIndex(indice)
        self._botoes[indice].setChecked(True)
        self._mostrar_cabecalho(indice)
        self.currentChanged.emit(indice)

    def _mostrar_cabecalho(self, indice):
        self.titulo_pagina.setText(self._titulos[indice].upper())
        self.subtitulo_pagina.setText(self._subtitulos[indice])
        self.subtitulo_pagina.setVisible(bool(self._subtitulos[indice]))

    def setCornerWidget(self, widget, canto=Qt.Corner.TopRightCorner):
        self._cantos[canto] = widget
        self._rodape.addWidget(widget)
        self._atualizar_textos()

    def cornerWidget(self, canto=Qt.Corner.TopRightCorner):
        return self._cantos.get(canto)

    def botao(self, indice):
        return self._botoes[indice]

    # ----- abrir e recolher -----
    def _aberto(self):
        return self._largura > LARGURA_RECOLHIDA

    def _ao_entrar(self):
        self._timer_fechar.stop()
        if not self.alfinete.isChecked() and self._largura < LARGURA_ABERTA:
            self._timer_abrir.start()

    def _ao_sair(self):
        self._timer_abrir.stop()
        if not self.alfinete.isChecked():
            self._timer_fechar.start()

    def _recolher_se_solto(self):
        if not self.alfinete.isChecked():
            self._animar_para(LARGURA_RECOLHIDA)

    def _ao_alfinetar(self, fixo):
        preferencias.salvar({"menu_fixo": fixo}, self._caminho_preferencias)
        self._atualizar_alfinete()
        if fixo:
            self._reserva.setFixedWidth(LARGURA_ABERTA)
            self._animar_para(LARGURA_ABERTA)
        else:
            self._reserva.setFixedWidth(LARGURA_RECOLHIDA)
            # Soltar com o cursor ainda em cima mantem aberto ate' ele sair.
            if not self.menu.underMouse():
                self._animar_para(LARGURA_RECOLHIDA)

    def _animar_para(self, alvo):
        self._animacao.stop()
        if self._animacao.duration() <= 0 or not self.isVisible():
            self._aplicar_largura(alvo)
            return
        self._animacao.setStartValue(self._largura)
        self._animacao.setEndValue(alvo)
        self._animacao.start()

    def _aplicar_largura(self, largura):
        self._largura = int(largura)
        self.menu.setGeometry(0, 0, self._largura, self.height())
        self.menu.raise_()
        self._atualizar_textos()

    def _atualizar_textos(self):
        # So' mostra os nomes com o menu inteiro aberto: no meio da animacao
        # o texto cortado pela metade parece defeito.
        aberto = self._largura >= LARGURA_ABERTA
        for botao, titulo in zip(self._botoes, self._titulos):
            botao.setText(titulo if aberto else "")
        self._marca.setText("MyPC Monitor" if aberto else "")
        self.alfinete.setVisible(aberto)
        for widget in self._cantos.values():
            widget.setVisible(aberto)

    def _atualizar_alfinete(self):
        cor = estilo.ACENTO if self.alfinete.isChecked() else estilo.TEXTO_FRACO
        self.alfinete.setIcon(icone(_ALFINETE, cor, 16))
        self.alfinete.setToolTip(
            "Soltar o menu (recolhe ao tirar o cursor)" if self.alfinete.isChecked()
            else "Fixar o menu aberto")

    def resizeEvent(self, evento):
        super().resizeEvent(evento)
        self.menu.setGeometry(0, 0, self._largura, self.height())
        self.menu.raise_()
