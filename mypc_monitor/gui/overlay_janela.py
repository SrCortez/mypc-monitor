"""Janela do overlay: CPU, GPU e RAM, uma linha cada, sempre por cima, travavel e
arrastavel. Processo proprio (monitor.py overlay), nao a janela principal.

Travada (padrao): clique atravessa para o que estiver embaixo -- o jogo ou
o desktop -- via `WindowTransparentForInput`. Destravada: aceita clique e
arrasto para reposicionar, e a posicao so' e' salva ao travar de novo, nao a
cada pixel (regra do spec: nao gravar disco a cada movimento do mouse).

`WindowDoesNotAcceptFocus`: o overlay nunca rouba o foco do jogo, mesmo
destravado.
"""

from pathlib import Path

from PyQt6.QtCore import QPoint, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter
from PyQt6.QtWidgets import (
    QGridLayout, QLabel, QMenu, QSystemTrayIcon, QWidget,
)

from mypc_monitor import local
from mypc_monitor.gui import overlay_preferencias
from mypc_monitor.gui.overlay_modelo import CAMPO_POR_CHAVE, ModeloOverlay

INTERVALO_MS = 1000
MARGEM_PADRAO = 20
RAIO_CANTO = 6

CAMINHO_ICONE = Path(__file__).resolve().parent / "icone.ico"

# Uma linha por peca: titulo, uso e temperatura (a RAM nao tem temperatura).
# Antes eram duas linhas de numeros soltos ("20% 9% 47%" / "64 °C 33 °C"), e
# o dono nao sabia de quem era cada um (08/12/2026).
_LINHAS = (
    ("CPU", "cpu", "cpu_temp"),
    ("GPU", "gpu", "gpu_temp"),
    ("RAM", "ram", None),
)

_COR_NUMERO = "color: #e8eaee;"
_COR_TITULO = "color: #8a929c;"

# Pior caso de largura de texto que os rotulos vao mostrar de verdade (F2):
# "100%" para as tres celulas de percentual, "100 °C" para as duas de
# temperatura. Usado so' para medir a largura ANTES de ancorar o canto
# padrao -- os rotulos voltam ao placeholder depois da medicao, porque o
# timer ainda nao rodou.
_TEXTO_PIOR_CASO_PERCENTUAL = "100%"
_TEXTO_PIOR_CASO_TEMPERATURA = "100 °C"

# Caixa de fundo travada/destravada -- ver o comentario de `paintEvent` sobre
# por que isto e' desenhado a mao em vez de vir da folha de estilo.
_FUNDO_TRAVADO = QColor(20, 22, 26, 160)
_FUNDO_DESTRAVADO = QColor(20, 22, 26, 200)
_BORDA_DESTRAVADO = QColor(0x4f, 0xd1, 0xe0)


DICA_BANDEJA = "MyPC Monitor -- overlay"


def _tela_em(x, y):
    """A tela que contem o ponto `(x, y)`, ou None se nenhuma contem.

    Auditoria 3-gui I6: `self.screen()` ANTES do primeiro `move` e' a tela
    primaria, nao a tela onde a posicao salva esta' -- num segundo monitor,
    a posicao era puxada para dentro da primaria. Funcao de modulo para os
    testes trocarem por telas de geometria fixa."""
    return QGuiApplication.screenAt(QPoint(x, y))


def _encerrar():
    """Funcao de modulo para os testes trocarem: `QApplication.quit` de verdade
    encerraria o laco da suite."""
    from PyQt6.QtWidgets import QApplication
    QApplication.quit()


class JanelaOverlay(QWidget):
    def __init__(self, modelo=None, caminho_preferencias=None, parent=None):
        super().__init__(parent)
        self._modelo = modelo if modelo is not None else ModeloOverlay()
        self._caminho_preferencias = caminho_preferencias
        self._travada = True
        self._offset_arrasto = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        # QWidget so pinta fundo vindo da folha com este atributo ligado (mesma
        # regra ja documentada em cartao.py) -- mantido porque um teste de
        # regressao cobra este atributo especificamente, mas sozinho ele NAO
        # basta para esta janela: ver o comentario de `paintEvent` embaixo.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        grade = QGridLayout(self)
        grade.setContentsMargins(10, 8, 10, 8)
        grade.setHorizontalSpacing(10)
        grade.setVerticalSpacing(2)
        fonte = QFont("Consolas", 12)
        self._rotulos = {}
        sem_sensor = local.campos_sem_sensor()
        for linha, (titulo, *chaves) in enumerate(_LINHAS):
            # Sem sensor nesta maquina (`local.json`): a celula some, e a linha
            # inteira quando nao sobra nenhuma.
            chaves = [None if CAMPO_POR_CHAVE.get(c) in sem_sensor else c
                      for c in chaves]
            if not any(chaves):
                continue
            # So' a cor -- nunca "background: transparent;" aqui. Um QLabel
            # sem folha propria simplesmente nao pinta fundo, e basta; com
            # "background: transparent" a folha da janela deixa de casar
            # sozinha com o widget pai (ver `paintEvent`).
            rotulo_titulo = QLabel(titulo)
            rotulo_titulo.setFont(fonte)
            rotulo_titulo.setStyleSheet(_COR_TITULO)
            grade.addWidget(rotulo_titulo, linha, 0)
            for coluna, chave in enumerate(chaves, start=1):
                if chave is None:
                    continue
                rotulo = QLabel("—")
                rotulo.setFont(fonte)
                rotulo.setStyleSheet(_COR_NUMERO)
                # A direita: "9%" embaixo de "20%" alinha pelo sinal.
                rotulo.setAlignment(
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                )
                grade.addWidget(rotulo, linha, coluna)
                self._rotulos[chave] = rotulo

        preferencias = overlay_preferencias.carregar(self._caminho_preferencias)
        if preferencias["x"] is not None and preferencias["y"] is not None:
            x, y = preferencias["x"], preferencias["y"]
            # F2: uma posicao salva num monitor/resolucao que nao existe mais
            # nao pode deixar a janela fora de alcance para sempre -- grudar
            # de volta na tela atual.
            tela = _tela_em(x, y) or self._tela_primaria()
            if tela is not None:
                # A janela INTEIRA tem de caber, com a largura do pior caso
                # de texto: grudar so' o canto deixava (5000, 5000) em
                # (1919, 1031), 1 de 3190 pixels na tela (auditoria I6).
                largura = self._medir_largura_pior_caso()
                x, y = self._grudar_na_tela(
                    x, y, tela.availableGeometry(), largura, self.height()
                )
            self.move(x, y)
        else:
            self._ir_para_canto_padrao()

        self._icone_bandeja = self._montar_bandeja()

        self._timer = QTimer(self)
        self._timer.setInterval(INTERVALO_MS)
        self._timer.timeout.connect(self.atualizar)
        self._timer.start()

        self._aplicar_transparencia_a_clique()

    def _ir_para_canto_padrao(self):
        tela = self.screen() or self._tela_primaria()
        if tela is None:
            self.move(MARGEM_PADRAO, MARGEM_PADRAO)
            return
        geometria = tela.availableGeometry()
        largura = self._medir_largura_pior_caso()
        x = geometria.right() - largura - MARGEM_PADRAO
        y = geometria.top() + MARGEM_PADRAO
        x, y = self._grudar_na_tela(x, y, geometria, largura, self.height())
        self.move(x, y)

    def _medir_largura_pior_caso(self):
        """Largura da janela com o PIOR CASO de texto nos rotulos ("100%" /
        "100 °C"), nao o placeholder curto ("—") que eles mostram antes do
        primeiro tique.

        F2: ancorar a borda direita pela largura do placeholder e' o defeito
        -- o primeiro `atualizar()` de verdade alarga os rotulos com numeros
        reais, e a janela cresce para a DIREITA a partir da mesma borda,
        passando a tela (medido: 69 a 96 px alem da borda num monitor de
        1920 px). Medir com o pior caso ANTES de ancorar evita o crescimento;
        os rotulos voltam ao placeholder logo depois, porque o timer ainda
        nao rodou.
        """
        originais = {chave: rotulo.text() for chave, rotulo in self._rotulos.items()}
        for chave, rotulo in self._rotulos.items():
            pior_caso = (
                _TEXTO_PIOR_CASO_TEMPERATURA
                if chave in ("cpu_temp", "gpu_temp")
                else _TEXTO_PIOR_CASO_PERCENTUAL
            )
            rotulo.setText(pior_caso)
        self.adjustSize()
        largura = self.width()
        for chave, texto in originais.items():
            self._rotulos[chave].setText(texto)
        return largura

    @staticmethod
    def _grudar_na_tela(x, y, geometria, largura=0, altura=0):
        """Clampa `(x, y)` para que a janela de `largura` x `altura` caiba
        INTEIRA em `availableGeometry()` -- cobre tanto o canto padrao quanto
        uma posicao salva (`overlay_preferencias`) de um monitor ou resolucao
        que nao existe mais.

        O limite e' `left + width - largura`, nao `right()`: `QRect.right()`
        e' `left + width - 1`, e clampar o CANTO nele deixava 1 pixel da
        janela na tela (auditoria 3-gui I6). Janela maior que a tela fica
        com o canto superior esquerdo visivel."""
        limite_x = geometria.left() + geometria.width() - largura
        limite_y = geometria.top() + geometria.height() - altura
        return (
            max(geometria.left(), min(x, limite_x)),
            max(geometria.top(), min(y, limite_y)),
        )

    @staticmethod
    def _tela_primaria():
        from PyQt6.QtWidgets import QApplication
        instancia = QApplication.instance()
        return instancia.primaryScreen() if instancia is not None else None

    def _montar_bandeja(self):
        icone = QIcon(str(CAMINHO_ICONE)) if CAMINHO_ICONE.exists() else QIcon()
        bandeja = QSystemTrayIcon(icone, self)
        menu = QMenu()
        self._acao_travar = menu.addAction("Destravar posição")
        self._acao_travar.triggered.connect(self._alternar_trava)
        acao_sair = menu.addAction("Desligar overlay")
        acao_sair.triggered.connect(self.sair)
        bandeja.setContextMenu(menu)
        bandeja.setToolTip(DICA_BANDEJA)
        bandeja.show()
        return bandeja

    def _alternar_trava(self):
        if self._travada:
            self.destravar()
        else:
            self.travar()

    def sair(self):
        """Fecha E desliga: grava "desligado" para a chave da janela principal
        mostrar a verdade e o overlay nao voltar no proximo logon. E' tambem o
        que o pedido da chave (`ServidorDoOverlay`) chama."""
        overlay_preferencias.definir_ligado(False, self._caminho_preferencias)
        _encerrar()

    def atualizar(self):
        self._modelo.atualizar()
        textos = self._modelo.textos()
        for chave, rotulo in self._rotulos.items():
            rotulo.setText(textos.get(chave, "—"))
        # O motivo dos tracos (auditoria 3-gui M6): "coletor parado ha N
        # min", falha do banco ou banco sem amostra. Na dica da bandeja, e
        # nao na janela -- o overlay fica sobre o jogo e tem duas linhas.
        aviso = self._modelo.aviso()
        dica = f"{DICA_BANDEJA}\n{aviso}" if aviso else DICA_BANDEJA
        self._icone_bandeja.setToolTip(dica)

    def textos_desenhados(self):
        return {chave: rotulo.text() for chave, rotulo in self._rotulos.items()}

    def aviso(self):
        return self._modelo.aviso()

    def travada(self):
        return self._travada

    def destravar(self):
        self._travada = False
        self._acao_travar.setText("Travar posição")
        self.update()  # repinta com a borda de destravado -- ver `paintEvent`
        self._aplicar_transparencia_a_clique()

    def travar(self):
        self._travada = True
        self._acao_travar.setText("Destravar posição")
        self.update()  # repinta sem a borda -- ver `paintEvent`
        overlay_preferencias.salvar(
            {"x": self.x(), "y": self.y()}, self._caminho_preferencias
        )
        self._aplicar_transparencia_a_clique()

    def paintEvent(self, evento):
        # A caixa de fundo semitransparente e' desenhada a mao, NAO pela
        # folha de estilo. Medido nesta janela (Tool + FramelessWindowHint +
        # WindowStaysOnTop + WA_TranslucentBackground): mesmo com
        # WA_StyledBackground ligado, um `background-color` de QSS nunca
        # pinta o retangulo inteiro do widget -- so' os widgets FILHOS sem
        # folha propria acabam herdando a regra e pintando cada um o seu
        # proprio pedaco, deixando a margem e o vao entre celulas
        # transparentes (a "caixa" vira remendos atras de cada numero, nao
        # um cartao unico). Um widget vazio, sem filho nenhum, com a mesma
        # folha e os mesmos atributos tambem nao pinta nada, mesmo com
        # `repaint()` explicito e dezenas de ciclos de evento -- nao e'
        # questao de tempo. `QPainter` direto no `paintEvent` e' o jeito
        # confiavel: 7168 de 7200 pixels pintados (o resto e' o
        # arredondamento antialiased do canto) contra 0 de 7200 da folha de
        # estilo, no mesmo widget, na mesma maquina.
        pintor = QPainter(self)
        pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
        pintor.setPen(Qt.PenStyle.NoPen)
        pintor.setBrush(_FUNDO_DESTRAVADO if not self._travada else _FUNDO_TRAVADO)
        pintor.drawRoundedRect(self.rect(), RAIO_CANTO, RAIO_CANTO)
        if not self._travada:
            caneta = pintor.pen()
            caneta.setStyle(Qt.PenStyle.SolidLine)
            caneta.setWidth(1)
            caneta.setColor(_BORDA_DESTRAVADO)
            pintor.setPen(caneta)
            pintor.setBrush(Qt.BrushStyle.NoBrush)
            ajustado = self.rect().adjusted(0, 0, -1, -1)
            pintor.drawRoundedRect(ajustado, RAIO_CANTO, RAIO_CANTO)

    def _aplicar_transparencia_a_clique(self):
        # Trocar WindowTransparentForInput exige esconder e mostrar de novo
        # para o Qt reaplicar as flags da janela -- comportamento conhecido
        # do Qt, nao um descuido.
        visivel_antes = self.isVisible()
        flags = self.windowFlags()
        if self._travada:
            flags |= Qt.WindowType.WindowTransparentForInput
        else:
            flags &= ~Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(flags)
        if visivel_antes:
            self.show()

    def mover_para(self, x, y):
        """Move a janela. So' faz efeito destravada -- e' o metodo que
        `mousePressEvent`/`mouseMoveEvent` chamam por baixo, e tambem o que
        os testes chamam direto, sem mouse de verdade."""
        if self._travada:
            return
        self.move(x, y)

    def posicao(self):
        return (self.x(), self.y())

    def mousePressEvent(self, evento):
        if not self._travada and evento.button() == Qt.MouseButton.LeftButton:
            self._offset_arrasto = evento.globalPosition().toPoint() - self.pos()
        super().mousePressEvent(evento)

    def mouseMoveEvent(self, evento):
        if not self._travada and self._offset_arrasto is not None:
            novo = evento.globalPosition().toPoint() - self._offset_arrasto
            self.mover_para(novo.x(), novo.y())
        super().mouseMoveEvent(evento)

    def mouseReleaseEvent(self, evento):
        self._offset_arrasto = None
        super().mouseReleaseEvent(evento)
