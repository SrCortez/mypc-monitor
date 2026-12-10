"""Aba Sessoes: uma barra por dia, ligado contra em uso, o suspenso empilhado
sobre o ligado, e um ⚠ vermelho acima de todo dia em que a maquina caiu.

Passar o mouse num dia mostra uma caixinha com os numeros dele; clicar fixa
um painel embaixo do grafico com a faixa de 0-24 h e as sessoes do dia (spec
2026-10-23-aba-sessoes-detalhe, §2). Sem nada fixado, o painel acompanha o
mouse.

A aba NAO faz conta: caixinha, painel, grafico e resumo leem o mesmo
dicionario por dia de `ModeloSessoes` (spec §3, "uma conta so'"). E nao vai
ao banco ao mover o mouse: o periodo e' carregado uma vez, em `atualizar`.
"""

import datetime as dt
import math
import time

import pyqtgraph as pg
from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (
    QAbstractItemView, QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QSizePolicy,
    QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from mypc_monitor import sessoes
from mypc_monitor.gui import estilo
from mypc_monitor.gui.componentes import CartaoNumero, Pilulas
from mypc_monitor.gui.frescor import texto_atualizado
from mypc_monitor.gui.modelo_sessoes import ESTADO_LIGADO_SEM_USO, ModeloSessoes

DIAS_PADRAO = 14
PERIODOS_DIAS = (14, 30)

COR_LIGADO = estilo.SERIES["ligado"]
COR_EM_USO = estilo.SERIES["cpu"]
# Cinza azulado: o sono nao e' uso nem maquina acordada, e nao pode competir
# com as duas cores de manchete.
COR_SUSPENSO = estilo.SERIES["neutro"]
COR_QUEDA = estilo.SERIES["alerta"]
# Fundo da faixa de 0-24 h: o desligado e' o que sobra, sem cor propria.
COR_DESLIGADO = estilo.BORDA
COR_TEXTO = estilo.TEXTO
COR_TEXTO_FRACO = estilo.TEXTO_FRACO

TRACO = "—"
CONVITE_PAINEL = "Passe o mouse num dia para ver o detalhe; clique para fixar."
DESLIGADA_O_DIA_TODO = "máquina desligada o dia todo"
# Quatro linhas visiveis; o dia mais cheio da prova (17/10: uma queda, tres
# reinicios e outra queda) tem cinco sessoes, e a quinta aparece rolando a
# tabela. Troca consciente pela altura minima do grafico a 940x640.
LINHAS_VISIVEIS_DA_TABELA = 4
# Altura minima do grafico: a caixinha mais alta (8 linhas, dia com queda e
# "nao medido") mais o eixo. Abaixo disso a janela cresce em vez de esmagar o
# grafico (revisao da Task 4: 216 px a 940x640, e a 800x500 a caixinha era
# cortada e a linha da queda sumia).
ALTURA_MINIMA_DO_GRAFICO = 230

SIMBOLO_AVISO = "⚠"
# No Windows de verdade o ⚠ cai no Segoe UI Emoji, que pinta o desenho
# amarelo/laranja e IGNORA a cor do texto -- o "⚠ vermelho" do spec saia
# amarelo, e `\ufe0e` nao muda isso (revisao da Task 4, medido na tela nativa;
# o offscreen dos testes nao tem a fonte de emoji e escondia o defeito). So' a
# fonte de simbolos pedida explicitamente da' um ⚠ que obedece a cor.
FONTE_DO_AVISO = "Segoe UI Symbol"


def aviso_html(html):
    """Poe cada ⚠ de um texto RICO num span com a fonte de simbolos. Todo
    html desta aba que leva um ⚠ passa por aqui."""
    return html.replace(
        SIMBOLO_AVISO,
        f"<span style=\"font-family:'{FONTE_DO_AVISO}'\">{SIMBOLO_AVISO}</span>",
    )


def fonte_com_aviso(fonte):
    """A mesma fonte, com a de simbolos antes do fallback do sistema: o
    texto continua na fonte da tabela e so' o ⚠ sai da de simbolos."""
    nova = QFont(fonte)
    nova.setFamilies([fonte.family(), FONTE_DO_AVISO])
    return nova

ALTURA_LINHA_DA_TABELA = 26

# Os quatro jeitos de uma sessao terminar (spec §2.6). `None` e' a sessao em
# curso: o `fim` dela e' o "agora" da ultima importacao, provisorio.
COMO_TERMINOU = {
    sessoes.MOTIVO_DESLIGAMENTO: "desligou normal",
    sessoes.MOTIVO_REINICIO: "reiniciou",
    sessoes.MOTIVO_INESPERADO: f"caiu sem aviso {SIMBOLO_AVISO}",
    None: "em andamento",
}


def rotulo_do_dia(dia_texto):
    """`2026-10-09` -> `09/10`. O resto do app le dd/mm; `dia[5:]` dava
    `10-09`, que se le como 10 de setembro (auditoria 3-gui M3)."""
    return dt.datetime.strptime(dia_texto, "%Y-%m-%d").strftime("%d/%m")


def formatar_horas(segundos):
    horas = int(segundos // 3600)
    minutos = int((segundos % 3600) // 60)
    return f"{horas}h{minutos:02d}"


def indice_do_dia(x, quantidade):
    """O dia sob a coordenada `x` do grafico (a barra `i` e' centrada em
    `i`), ou `None` fora das barras. `floor(x + 0.5)`, e nao `round`: o
    arredondamento bancario mandaria 0,5 e 1,5 para lados diferentes."""
    if quantidade <= 0:
        return None
    indice = math.floor(x + 0.5)
    if 0 <= indice < quantidade:
        return indice
    return None


def _medido(segundos, ligado_s):
    """`None` e' "nao medido" -- nunca `0h00` (regra 1). Num dia sem nada
    ligado nao havia o que medir, e o traco diz isso sem afirmar zero."""
    if segundos is None:
        return "não medido" if ligado_s > 0 else TRACO
    return formatar_horas(segundos)


def _quedas(n):
    return f"{SIMBOLO_AVISO} {n} queda" if n == 1 else f"{SIMBOLO_AVISO} {n} quedas"


def numeros_do_dia(dia, hoje=False):
    """`[(rotulo, valor, vermelho)]` na ordem da caixinha e do painel. Os
    dois montam o texto a partir DESTA lista, que so' le o dicionario."""
    numeros = [
        ("Ligado", formatar_horas(dia["ligado_s"]), False),
        ("Em uso", _medido(dia["em_uso_s"], dia["ligado_s"]), False),
        ("Ocioso", _medido(dia["ocioso_s"], dia["ligado_s"]), False),
    ]
    # `> 0`, nao falsy: e' um float que pode ser 0.0, e so' some quando e'.
    if dia["nao_medido_s"] > 0:
        numeros.append(("Não medido", formatar_horas(dia["nao_medido_s"]), False))
    numeros.append(("Suspenso", formatar_horas(dia["suspenso_s"]), False))
    desligado = formatar_horas(dia["desligado_s"])
    if hoje:
        desligado = f"{desligado} (até agora)"
    numeros.append(("Desligado", desligado, False))
    if dia["quedas"] > 0:
        numeros.append((None, _quedas(dia["quedas"]), True))
    return numeros


def _hora(instante):
    return time.strftime("%H:%M", time.localtime(instante))


def _data_hora(instante):
    return time.strftime("%d/%m %H:%M", time.localtime(instante))


def linha_da_sessao(sessao, inicio_dia, fim_dia):
    """`(ligou, desligou, duracao, como_terminou)` de uma sessao no dia.

    Uma sessao que atravessa a meia-noite leva data e hora nas DUAS pontas
    (spec §2.5); as do proprio dia, so' a hora. A duracao e' a da sessao
    inteira. `~` quando o fim de uma queda e' aproximado (a hora da queda nao
    foi medida; ver `modelo_sessoes._sessoes_ligado`). A sessao em curso nao
    tem hora de desligar: o `fim` dela e' o "agora" da ultima importacao."""
    inicio, fim = sessao["inicio"], sessao["fim"]
    atravessa = inicio < inicio_dia or fim > fim_dia
    formato = _data_hora if atravessa else _hora
    til = "~" if sessao.get("aproximado") else ""
    motivo = sessao.get("motivo_fim")
    desligou = TRACO if motivo is None else f"{til}{formato(fim)}"
    return (
        formato(inicio),
        desligou,
        f"{til}{formatar_horas(fim - inicio)}",
        COMO_TERMINOU.get(motivo, str(motivo)),
    )


def _limites_do_dia(dia_texto):
    inicio = dt.datetime.strptime(dia_texto, "%Y-%m-%d")
    return inicio.timestamp(), (inicio + dt.timedelta(days=1)).timestamp()


class FaixaDoDia(QWidget):
    """A faixa de 0 h a 24 h: QUANDO a maquina esteve em uso, ligada, suspensa
    ou desligada. Pintada a mao, sem folha de estilo (a armadilha do
    `WA_StyledBackground`, no CLAUDE.md).

    Desligado e' o fundo: trecho sem dado nao vira "ligado" (spec §3). O
    `ligado_sem_uso` e' a parte do ligado sem registro do coletor -- ciano
    claro hachurado, "ligado, uso nao medido" (spec §3a.2). Depois de
    `limite_s` (hoje, depois de agora) o dia ainda nao aconteceu: hachura
    cinza, e nao desligado."""

    ALTURA_BARRA = 18
    MARGEM = 6
    CORES = {
        "em_uso": COR_EM_USO,
        "ocioso": COR_LIGADO,
        "suspenso": COR_SUSPENSO,
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._faixa = []
        self._limite_s = 86400.0
        self.setMinimumHeight(self.ALTURA_BARRA + 18)

    def mostrar(self, faixa, limite_s):
        self._faixa = list(faixa)
        self._limite_s = limite_s
        self.update()

    def faixa(self):
        return list(self._faixa)

    def x_da_hora(self, hora):
        largura = self.width() - 2 * self.MARGEM
        return self.MARGEM + largura * hora / 24.0

    def y_do_meio_da_barra(self):
        return 2 + self.ALTURA_BARRA / 2

    def paintEvent(self, _evento):
        pintor = QPainter(self)
        try:
            topo = 2
            esquerda = self.x_da_hora(0)
            largura = self.x_da_hora(24) - esquerda
            pintor.fillRect(
                QRectF(esquerda, topo, largura, self.ALTURA_BARRA),
                QColor(COR_DESLIGADO),
            )
            for inicio_s, fim_s, estado in self._faixa:
                x0 = self.x_da_hora(inicio_s / 3600)
                x1 = self.x_da_hora(fim_s / 3600)
                # Pelo menos 1 px: um reinicio de um minuto nao pode sumir.
                retangulo = QRectF(x0, topo, max(1.0, x1 - x0), self.ALTURA_BARRA)
                if estado == ESTADO_LIGADO_SEM_USO:
                    cor = QColor(COR_LIGADO)
                    cor.setAlpha(90)
                    pintor.fillRect(retangulo, cor)
                    pintor.fillRect(
                        retangulo,
                        QBrush(QColor(COR_LIGADO), Qt.BrushStyle.BDiagPattern),
                    )
                else:
                    pintor.fillRect(
                        retangulo, QColor(self.CORES.get(estado, COR_LIGADO))
                    )
            if self._limite_s < 86400:
                x0 = self.x_da_hora(self._limite_s / 3600)
                futuro = QRectF(x0, topo, self.x_da_hora(24) - x0, self.ALTURA_BARRA)
                pintor.fillRect(futuro, QColor(estilo.FUNDO_CARTAO))
                pintor.fillRect(
                    futuro, QBrush(QColor(estilo.BORDA), Qt.BrushStyle.FDiagPattern)
                )
            pintor.setPen(QPen(QColor(COR_TEXTO_FRACO)))
            fonte = pintor.font()
            fonte.setPointSizeF(7.5)
            pintor.setFont(fonte)
            base = topo + self.ALTURA_BARRA
            for hora in (0, 6, 12, 18, 24):
                x = self.x_da_hora(hora)
                pintor.drawLine(QPointF(x, base), QPointF(x, base + 3))
                texto = f"{hora}h"
                largura_texto = pintor.fontMetrics().horizontalAdvance(texto)
                x_texto = min(
                    max(0.0, x - largura_texto / 2), self.width() - largura_texto
                )
                pintor.drawText(QPointF(x_texto, base + 14), texto)
        finally:
            pintor.end()


def _amostra(cor, hachura=False):
    if hachura:
        return f'<span style="color:{cor}">▨</span>'
    return f'<span style="color:{cor}">■</span>'


class AbaSessoes(QWidget):
    def __init__(self, conexao, modelo=None, relogio=None, parent=None):
        super().__init__(parent)
        self._modelo = modelo if modelo is not None else ModeloSessoes(conexao)
        self._agora = relogio if relogio is not None else time.time
        self._periodo = DIAS_PADRAO
        self._dias = []
        self._dia_fixo = None
        self._dia_painel = None
        self._dia_dica = None
        self._painel_texto = ""

        self._seletor = Pilulas()  # mesma API da lista (componentes.py)
        for dias in PERIODOS_DIAS:
            self._seletor.addItem(f"{dias} dias", dias)
        self._seletor.currentIndexChanged.connect(self._ao_escolher)

        self._resumo = QLabel("")
        self._resumo.setObjectName("faixa")
        self._resumo_texto = ""

        # Legenda FORA do grafico, como no Historico: a do pyqtgraph ficava
        # dentro da area e cobria o topo das barras (prova da Task 7,
        # 23/10/2026). Duas cores sem legenda, numa aba cujo assunto e'
        # "ligado x em uso", deixam o leitor sem saber qual e' qual.
        self._rotulos_da_legenda = []
        legenda = QHBoxLayout()
        for amostra, texto in (
            (_amostra(COR_LIGADO), "Ligado"),
            (_amostra(COR_EM_USO), "Em uso"),
            (_amostra(COR_SUSPENSO), "Suspenso"),
            (f'<span style="color:{COR_QUEDA}">{SIMBOLO_AVISO}</span>', "dia com queda"),
        ):
            item = QLabel(aviso_html(f"{amostra} {texto}"))
            item.setObjectName("detalhe")
            self._rotulos_da_legenda.append(item)
            legenda.addWidget(item)
        legenda.addStretch()

        self._plot = pg.PlotWidget()
        self._plot.setMouseEnabled(x=False, y=False)
        self._plot.setMenuEnabled(False)
        self._plot.hideButtons()
        self._plot.showGrid(y=True, alpha=0.15)
        self._plot.getAxis("left").setLabel("horas")
        # Um dia tem no maximo 24 h; o resto e' para o ⚠ acima de uma barra
        # cheia caber dentro da area. 27 deixava a caixa do ⚠ quase 1 px
        # para fora no topo (medido na cena, revisao da Task 4).
        self._plot.setYRange(0, 28, padding=0)
        self._plot.setMinimumHeight(ALTURA_MINIMA_DO_GRAFICO)
        self._plot.getAxis("left").setTicks(
            [[(h, str(h)) for h in (0, 6, 12, 18, 24)]]
        )
        self._barras = []
        self._avisos = []
        self._alturas_de_uso = []
        self._alturas_de_suspenso = []
        self._bases_de_suspenso = []
        self._rotulos_do_eixo = []

        # Contorno do dia sob o mouse e do dia fixado.
        self._realce_mouse = pg.BarGraphItem(
            x=[0], height=[0], width=0.84, brush=None,
            pen=pg.mkPen(estilo.TEXTO_FRACO, width=1),
        )
        self._realce_fixo = pg.BarGraphItem(
            x=[0], height=[0], width=0.84, brush=None,
            pen=pg.mkPen(estilo.TEXTO, width=2),
        )
        for realce in (self._realce_mouse, self._realce_fixo):
            realce.setZValue(20)
            realce.setVisible(False)
            self._plot.addItem(realce)

        # A caixinha: um QLabel filho do viewport, por cima do grafico, que
        # nao rouba os eventos do mouse (senao o grafico receberia `Leave` ao
        # passar por cima dela).
        self._dica = QLabel(self._plot.viewport())
        self._dica.setObjectName("dicaSessoes")
        self._dica.setStyleSheet(
            f"QLabel#dicaSessoes {{ background: {estilo.FUNDO_CARTAO}; color: {estilo.TEXTO};"
            f" border: 1px solid {estilo.BORDA}; border-radius: 6px; padding: 6px 9px;"
            " font-size: 12px; }"
        )
        self._dica.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._dica.hide()
        self._dica_texto = ""

        self._plot.scene().sigMouseMoved.connect(self._ao_mover_mouse)
        self._plot.scene().sigMouseClicked.connect(self._ao_clicar)
        # `sigMouseMoved` NAO dispara quando o mouse sai do widget (armadilha
        # do CLAUDE.md): sem o filtro, a caixinha ficaria congelada na tela.
        self._plot.installEventFilter(self)

        self._painel = self._montar_painel()

        topo = QHBoxLayout()
        topo.addWidget(QLabel("Período"))
        topo.addWidget(self._seletor)
        topo.addSpacing(12)
        topo.addWidget(self._resumo, 1)

        # Maquete Cockpit: o resumo em cartoes de numero grande.
        self._cartoes_resumo = [CartaoNumero() for _ in range(3)]
        faixa_cartoes = QHBoxLayout()
        for cartao in self._cartoes_resumo:
            faixa_cartoes.addWidget(cartao, 1)

        raiz = QVBoxLayout(self)
        raiz.addLayout(topo)
        raiz.addLayout(faixa_cartoes)
        raiz.addLayout(legenda)
        raiz.addWidget(self._plot, 1)
        raiz.addWidget(self._painel, 0)
        self._mostrar_no_painel(None)

    # ------------------------------------------------------------ montagem

    def _montar_painel(self):
        painel = QFrame()
        painel.setObjectName("painelSessoes")
        painel.setStyleSheet(
            f"QFrame#painelSessoes {{ background: {estilo.FUNDO_CARTAO};"
            f" border: 1px solid {estilo.BORDA}; border-radius: 4px; }}"
        )
        self._painel_cabecalho = QLabel("")
        self._painel_cabecalho.setWordWrap(True)
        self._painel_cabecalho.setTextFormat(Qt.TextFormat.RichText)
        self._painel_cabecalho.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
        )
        # Duas linhas sempre: numa janela estreita o cabecalho de um dia com
        # queda quebra a linha, e o painel nao pode mudar de altura (abaixo).
        self._painel_cabecalho.setFixedHeight(
            2 * self._painel_cabecalho.fontMetrics().lineSpacing() + 6
        )
        self._faixa = FaixaDoDia()
        self._faixa_legenda = QLabel(
            f"{_amostra(COR_EM_USO)} em uso &nbsp; "
            f"{_amostra(COR_LIGADO)} ligado, ocioso &nbsp; "
            f"{_amostra(COR_LIGADO, hachura=True)} ligado, uso não medido &nbsp; "
            f"{_amostra(COR_SUSPENSO)} suspenso &nbsp; "
            f'<span style="color:{COR_DESLIGADO}">■</span> desligado'
        )
        self._faixa_legenda.setObjectName("detalhe")
        self._tabela = QTableWidget(0, 4)
        self._tabela.setHorizontalHeaderLabels(
            ["Ligou", "Desligou", "Duração", "Como terminou"]
        )
        self._tabela.verticalHeader().setVisible(False)
        self._tabela.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._tabela.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._tabela.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._tabela.setShowGrid(False)
        self._tabela.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        # Alturas explicitas: as do Qt so' valem depois que a folha de estilo
        # da janela e' aplicada, e a conta feita antes deixava a quinta linha
        # atras de uma barra de rolagem (visto na prova da Task 4).
        self._tabela.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self._tabela.verticalHeader().setDefaultSectionSize(ALTURA_LINHA_DA_TABELA)
        self._tabela.horizontalHeader().setFixedHeight(ALTURA_LINHA_DA_TABELA)
        self._tabela.setFixedHeight(
            ALTURA_LINHA_DA_TABELA * (LINHAS_VISIVEIS_DA_TABELA + 1)
            + 2 * self._tabela.frameWidth() + 2
        )
        self._tabela_vazia = QLabel(DESLIGADA_O_DIA_TODO)
        self._tabela_vazia.setObjectName("detalhe")
        self._tabela_vazia.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
        )
        self._pilha = QStackedWidget()
        self._pilha.addWidget(self._tabela)
        self._pilha.addWidget(self._tabela_vazia)
        # A pilha segue o `sizeHint` da tabela (192 px na tela nativa), nao a
        # altura fixa dela: sem isto sobravam ~45 px vazios embaixo da tabela,
        # tirados do grafico (prova nativa da revisao da Task 4).
        self._pilha.setFixedHeight(self._tabela.height())

        # Altura FIXA, com ou sem dia, com uma ou cinco sessoes: se o painel
        # crescesse, o grafico encolheria e a barra sairia de baixo do mouse
        # enquanto ele anda (visto na prova da Task 4).
        for widget in (self._faixa, self._faixa_legenda, self._pilha):
            politica = widget.sizePolicy()
            politica.setRetainSizeWhenHidden(True)
            widget.setSizePolicy(politica)

        # O painel nunca cresce alem do que precisa: a sobra vai para o grafico.
        painel.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum
        )
        layout = QVBoxLayout(painel)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.addWidget(self._painel_cabecalho)
        layout.addWidget(self._faixa)
        layout.addWidget(self._faixa_legenda)
        layout.addWidget(self._pilha)
        return painel

    # ------------------------------------------------------------ periodo

    def periodo_dias(self):
        return self._periodo

    def opcoes_de_periodo(self):
        return [self._seletor.itemText(i) for i in range(self._seletor.count())]

    def escolher_periodo(self, dias):
        self._periodo = dias
        indice = self._seletor.findData(dias)
        if indice >= 0 and indice != self._seletor.currentIndex():
            # Sem o bloqueio, o sinal do seletor chamaria `atualizar` de novo.
            self._seletor.blockSignals(True)
            self._seletor.setCurrentIndex(indice)
            self._seletor.blockSignals(False)
        self.atualizar()

    def _ao_escolher(self, indice):
        self.escolher_periodo(self._seletor.itemData(indice))

    # ------------------------------------------------------------ carga

    def atualizar(self):
        fixo_texto = (
            self._dias[self._dia_fixo]["dia"] if self._dia_fixo is not None else None
        )
        try:
            self._modelo.carregar(self._periodo)
            dias = self._modelo.dias()
        except Exception as erro:
            # Nada do periodo anterior fica na tela como se valesse.
            self._dias = []
            self._desenhar()
            self._dia_fixo = None
            self._atualizar_realce_fixo()
            self.sair_do_grafico()
            self._mostrar_no_painel(None)
            self._definir_resumo(f"falha ao ler as sessões -- {erro}")
            return
        self._dias = dias
        self._desenhar()
        # O dia fixado sobrevive a recarga pela DATA: passada a meia-noite,
        # 05/09 muda de indice, e fixar pelo indice trocaria de dia calado.
        datas = [d["dia"] for d in dias]
        self._dia_fixo = datas.index(fixo_texto) if fixo_texto in datas else None
        self.sair_do_grafico()
        self._mostrar_no_painel(self._dia_fixo)
        self._atualizar_realce_fixo()
        self._montar_resumo()

    def _desenhar(self):
        for item in self._barras + self._avisos:
            self._plot.removeItem(item)
        self._barras = []
        self._avisos = []
        self._alturas_de_uso = []
        self._alturas_de_suspenso = []
        self._bases_de_suspenso = []
        self._rotulos_do_eixo = []
        dias = self._dias
        if not dias:
            self._plot.getAxis("bottom").setTicks([[]])
            return
        posicoes = list(range(len(dias)))
        self._plot.setXRange(-0.6, len(dias) - 0.4, padding=0)
        self._barras.append(pg.BarGraphItem(
            x=posicoes, height=[d["ligado_s"] / 3600 for d in dias],
            width=0.7, brush=COR_LIGADO, pen=pg.mkPen(None),
        ))
        # O suspenso empilhado em cima do ligado: a barra inteira e' o tempo
        # que o computador NAO esteve desligado, e a parte de cima diz quanto
        # disso foi sono.
        self._bases_de_suspenso = [d["ligado_s"] / 3600 for d in dias]
        self._alturas_de_suspenso = [d["suspenso_s"] / 3600 for d in dias]
        self._barras.append(pg.BarGraphItem(
            x=posicoes, y0=self._bases_de_suspenso,
            height=self._alturas_de_suspenso,
            width=0.7, brush=COR_SUSPENSO, pen=pg.mkPen(None),
        ))
        # Dia sem medicao de uso fica SEM barra, e nao com barra zero --
        # buraco desenhado como buraco. `is not None`, nunca `if d[...]`.
        com_uso = [
            (posicao, dia) for posicao, dia in zip(posicoes, dias)
            if dia["em_uso_s"] is not None
        ]
        if com_uso:
            self._alturas_de_uso = [dia["em_uso_s"] / 3600 for _, dia in com_uso]
            self._barras.append(pg.BarGraphItem(
                x=[posicao for posicao, _ in com_uso],
                height=self._alturas_de_uso,
                width=0.4, brush=COR_EM_USO, pen=pg.mkPen(None),
            ))
        for barra in self._barras:
            self._plot.addItem(barra)
        # ⚠ acima da barra INTEIRA (ligado + suspenso) de todo dia com queda.
        # Dia sem barra: o ⚠ fica no pe' da coluna (spec §7).
        for posicao, dia in zip(posicoes, dias):
            if dia["quedas"] > 0:
                aviso = pg.TextItem(
                    html=aviso_html(
                        f'<span style="color:{COR_QUEDA}; font-size:13pt">'
                        f"{SIMBOLO_AVISO}</span>"
                    ),
                    anchor=(0.5, 1.0),
                )
                aviso.setPos(posicao, self._altura(dia) + 0.2)
                aviso.setZValue(15)
                self._plot.addItem(aviso)
                self._avisos.append(aviso)
        self._rotulos_do_eixo = [rotulo_do_dia(d["dia"]) for d in dias]
        # Em 30 dias os rotulos se atropelam: um a cada dois, sempre com o de
        # hoje (o ultimo).
        passo = 1 if len(dias) <= 16 else 2
        ultimo = len(dias) - 1
        self._plot.getAxis("bottom").setTicks([[
            (p, r) for p, r in zip(posicoes, self._rotulos_do_eixo)
            if (ultimo - p) % passo == 0
        ]])

    @staticmethod
    def _altura(dia):
        return (dia["ligado_s"] + dia["suspenso_s"]) / 3600

    def _definir_resumo(self, texto, html=None):
        self._resumo_texto = texto
        self._resumo.setText(aviso_html(html) if html is not None else texto)

    def _montar_resumo(self):
        medidos = self._modelo.dias_com_uso_medido
        ligados = self._modelo.dias_ligados
        # O total de uso vale sobre os dias MEDIDOS, nao sobre o periodo.
        # Sem dizer isso, "Em uso 0h11 (14 dias)" leria como duas semanas sem
        # usar a maquina, quando o registro de uso so existia desde ontem. E
        # so' entre os dias LIGADOS: num dia desligado inteiro nao havia o que
        # medir (revisao da Task 4: "11 de 14" com tres dias desligados).
        if ligados == 0:
            alcance = f"({self._periodo} dias · máquina desligada)"
        elif medidos == ligados:
            alcance = f"({self._periodo} dias)"
        else:
            alcance = (
                f"({self._periodo} dias · uso medido em {medidos} de "
                f"{ligados} dias ligados)"
            )
        # Sem nenhum dia medido, o total de uso e' "nao medido", nunca 0h00
        # (regra 1).
        em_uso = (
            "não medido" if medidos == 0
            else formatar_horas(self._modelo.total_em_uso_s)
        )
        quedas = self._modelo.total_quedas
        ligado_s = self._modelo.total_ligado_s
        dias = max(1, ligados)
        self._cartoes_resumo[0].definir(
            "Ligado no período", formatar_horas(ligado_s),
            f"média {formatar_horas(ligado_s / dias)} por dia ligado" if ligados else "",
            COR_LIGADO)
        self._cartoes_resumo[1].definir(
            "Em uso", em_uso,
            f"{round(self._modelo.total_em_uso_s / ligado_s * 100)}% do tempo ligado"
            if medidos and ligado_s else "",
            COR_EM_USO)
        self._cartoes_resumo[2].definir(
            "Quedas sem aviso", str(quedas),
            "dias marcados com ⚠ no gráfico" if quedas else "nenhuma no período",
            COR_QUEDA if quedas else estilo.SERIES["neutro"])
        partes = [
            f"Ligado {formatar_horas(self._modelo.total_ligado_s)}",
            f"Em uso {em_uso}",
            f"Quedas {quedas}",
        ]
        partes_html = list(partes)
        if quedas > 0:
            partes_html[2] = (
                f'<span style="color:{COR_QUEDA}">{SIMBOLO_AVISO} Quedas {quedas}</span>'
            )
        # Spec §2.2: o suspenso so' "quando houver".
        suspenso_s = self._modelo.total_suspenso_s
        if suspenso_s > 0:
            partes.append(f"Suspenso {formatar_horas(suspenso_s)}")
            partes_html.append(partes[-1])
        fim = f"   {alcance}   ·   {texto_atualizado(self._agora())}"
        self._definir_resumo(
            "   ·   ".join(partes) + fim,
            "&nbsp;&nbsp;·&nbsp;&nbsp;".join(partes_html)
            + fim.replace("   ", "&nbsp;&nbsp;&nbsp;"),
        )

    # ------------------------------------------------------------ textos

    def _hoje(self, indice):
        # O ultimo dia da carga e' sempre hoje: o modelo carrega ate' agora.
        return indice == len(self._dias) - 1

    def _titulo(self, indice):
        hoje = " (hoje)" if self._hoje(indice) else ""
        return rotulo_do_dia(self._dias[indice]["dia"]) + hoje

    def texto_da_dica(self, indice):
        linhas = [self._titulo(indice)]
        for rotulo, valor, _vermelho in numeros_do_dia(
            self._dias[indice], self._hoje(indice)
        ):
            linhas.append(valor if rotulo is None else f"{rotulo}: {valor}")
        return "\n".join(linhas)

    def _html_da_dica(self, indice):
        linhas = [f"<b>{self._titulo(indice)}</b>"]
        for rotulo, valor, vermelho in numeros_do_dia(
            self._dias[indice], self._hoje(indice)
        ):
            if vermelho:
                linhas.append(f'<span style="color:{COR_QUEDA}"><b>{valor}</b></span>')
            else:
                linhas.append(
                    f'<span style="color:{COR_TEXTO_FRACO}">{rotulo}:</span>'
                    f" <b>{valor}</b>"
                )
        return "<br>".join(linhas)

    def _cabecalho_do_painel(self, indice, html):
        partes = []
        for rotulo, valor, vermelho in numeros_do_dia(
            self._dias[indice], self._hoje(indice)
        ):
            if not html:
                partes.append(valor if rotulo is None else f"{rotulo} {valor}")
            elif vermelho:
                partes.append(f'<span style="color:{COR_QUEDA}"><b>{valor}</b></span>')
            else:
                partes.append(
                    f'<span style="color:{COR_TEXTO_FRACO}">{rotulo}</span> <b>{valor}</b>'
                )
        if not html:
            return f"{self._titulo(indice)} — " + " · ".join(partes)
        fixo = ""
        if self._dia_fixo == indice:
            fixo = (
                f' <span style="color:{COR_TEXTO_FRACO}">'
                "(fixado · clique de novo para soltar)</span>"
            )
        return (
            f"<b>{self._titulo(indice)}</b>{fixo} — "
            + " &nbsp;·&nbsp; ".join(partes)
        )

    def _linhas(self, indice):
        dia = self._dias[indice]
        inicio_dia, fim_dia = _limites_do_dia(dia["dia"])
        return [
            (linha_da_sessao(s, inicio_dia, fim_dia), s.get("motivo_fim"))
            for s in dia["sessoes"]
        ]

    def texto_do_painel(self, indice):
        linhas = [self._cabecalho_do_painel(indice, html=False)]
        sessoes_do_dia = self._linhas(indice)
        if not sessoes_do_dia:
            linhas.append(DESLIGADA_O_DIA_TODO)
        for celulas, _motivo in sessoes_do_dia:
            linhas.append(" | ".join(celulas))
        return "\n".join(linhas)

    # ------------------------------------------------------------ painel

    def _mostrar_no_painel(self, indice):
        self._dia_painel = indice
        if indice is None:
            self._painel_cabecalho.setText(
                f'<span style="color:{COR_TEXTO_FRACO}">{CONVITE_PAINEL}</span>'
            )
            self._painel_texto = CONVITE_PAINEL
            self._faixa.hide()
            self._faixa_legenda.hide()
            self._pilha.hide()
            return
        self._painel_texto = self.texto_do_painel(indice)
        self._painel_cabecalho.setText(
            aviso_html(self._cabecalho_do_painel(indice, html=True))
        )
        dia = self._dias[indice]
        limite = 86400.0
        if self._hoje(indice):
            inicio_dia, _ = _limites_do_dia(dia["dia"])
            limite = min(86400.0, max(0.0, self._agora() - inicio_dia))
        self._faixa.mostrar(dia["faixa"], limite)
        self._faixa.show()
        self._faixa_legenda.show()
        linhas = self._linhas(indice)
        self._tabela.setRowCount(len(linhas))
        for linha, (celulas, motivo) in enumerate(linhas):
            for coluna, texto in enumerate(celulas):
                item = QTableWidgetItem(texto)
                if coluna == 3 and motivo == sessoes.MOTIVO_INESPERADO:
                    item.setForeground(QColor(COR_QUEDA))
                    fonte = fonte_com_aviso(self._tabela.font())
                    fonte.setBold(True)
                    item.setFont(fonte)
                else:
                    item.setForeground(QColor(COR_TEXTO))
                self._tabela.setItem(linha, coluna, item)
        self._pilha.setCurrentWidget(self._tabela if linhas else self._tabela_vazia)
        self._pilha.show()

    def fixar_dia(self, indice):
        self._dia_fixo = indice
        self._mostrar_no_painel(indice)
        self._atualizar_realce_fixo()

    def soltar_dia(self):
        self._dia_fixo = None
        self._atualizar_realce_fixo()
        # Solto, o painel volta a acompanhar o mouse; enquanto ele nao se
        # mexe, continua no dia que estava (tira so' a marca de fixado).
        self._mostrar_no_painel(self._dia_painel)

    def clicar_no_dia(self, indice):
        if indice is None:
            return
        if self._dia_fixo == indice:
            self.soltar_dia()
        else:
            self.fixar_dia(indice)

    def dia_fixado(self):
        return self._dia_fixo

    def dia_no_painel(self):
        return self._dia_painel

    def _atualizar_realce_fixo(self):
        self._realcar(self._realce_fixo, self._dia_fixo)

    def _realcar(self, realce, indice):
        if indice is None or indice >= len(self._dias):
            realce.setVisible(False)
            return
        realce.setOpts(
            x=[indice], height=[max(0.3, self._altura(self._dias[indice]))]
        )
        realce.setVisible(True)

    # ------------------------------------------------------------ mouse

    def mover_para_dia(self, indice):
        """O dia sob o mouse: a caixinha mostra ele e, sem nada fixado, o
        painel tambem. `None` (fora das barras) esconde a caixinha e deixa o
        painel como estava -- e' para la' que o dono leva o mouse para ler."""
        if indice is None or indice >= len(self._dias):
            self._esconder_dica()
            return
        if indice != self._dia_dica:
            self._dia_dica = indice
            self._dica_texto = self.texto_da_dica(indice)
            self._dica.setText(aviso_html(self._html_da_dica(indice)))
            self._dica.adjustSize()
            self._realcar(self._realce_mouse, indice)
        self._posicionar_dica(indice)
        self._dica.show()
        self._dica.raise_()
        if self._dia_fixo is None and indice != self._dia_painel:
            self._mostrar_no_painel(indice)

    def _posicionar_dica(self, indice):
        """Ao lado da barra, na altura do topo dela; do lado esquerdo quando
        nao cabe a direita. Sempre dentro do grafico."""
        vb = self._plot.getPlotItem().vb
        altura = self._altura(self._dias[indice])
        direita = self._plot.mapFromScene(
            vb.mapViewToScene(QPointF(indice + 0.45, altura))
        )
        esquerda = self._plot.mapFromScene(
            vb.mapViewToScene(QPointF(indice - 0.45, altura))
        )
        area = self._plot.viewport().rect()
        largura, alto = self._dica.width(), self._dica.height()
        x = direita.x() + 8
        if x + largura > area.width() - 4:
            x = esquerda.x() - 8 - largura
        y = direita.y() - alto / 2
        x = int(max(4, min(x, area.width() - largura - 4)))
        y = int(max(4, min(y, area.height() - alto - 4)))
        self._dica.move(x, y)

    def _esconder_dica(self):
        self._dia_dica = None
        self._dica.hide()
        self._realce_mouse.setVisible(False)

    def sair_do_grafico(self):
        self._esconder_dica()

    def dica_visivel(self):
        return not self._dica.isHidden()

    def texto_da_dica_na_tela(self):
        return self._dica_texto if self.dica_visivel() else ""

    def _indice_na_cena(self, pos):
        vb = self._plot.getPlotItem().vb
        if not vb.sceneBoundingRect().contains(pos):
            return None
        return indice_do_dia(vb.mapSceneToView(pos).x(), len(self._dias))

    def _ao_mover_mouse(self, pos):
        self.mover_para_dia(self._indice_na_cena(pos))

    def _ao_clicar(self, evento):
        if evento.button() != Qt.MouseButton.LeftButton:
            return
        self.clicar_no_dia(self._indice_na_cena(evento.scenePos()))

    def eventFilter(self, objeto, evento):
        if objeto is self._plot and evento.type() == QEvent.Type.Leave:
            self.sair_do_grafico()
        return False

    # ------------------------------------------------------------ para testes

    def quantidade_de_barras(self):
        return 0 if not self._barras else len(self._dias)

    def quantidade_de_avisos(self):
        """Os ⚠ que estao DESENHADOS no grafico agora."""
        return len([
            item for item in self._plot.getPlotItem().items
            if isinstance(item, pg.TextItem)
        ])

    def pontos_dos_avisos(self):
        return [(item.pos().x(), item.pos().y()) for item in self._avisos]

    def posicoes_dos_avisos(self):
        return [int(x) for x, _ in self.pontos_dos_avisos()]

    def textos_da_legenda(self):
        return [rotulo.text() for rotulo in self._rotulos_da_legenda]

    def alturas_de_uso(self):
        return list(self._alturas_de_uso)

    def alturas_de_suspenso(self):
        return list(self._alturas_de_suspenso)

    def bases_de_suspenso(self):
        return list(self._bases_de_suspenso)

    def rotulos_do_eixo(self):
        return list(self._rotulos_do_eixo)

    def cartoes_resumo(self):
        return list(self._cartoes_resumo)

    def texto_resumo(self):
        return self._resumo_texto

    def texto_do_painel_na_tela(self):
        return self._painel_texto

    def faixa_do_painel(self):
        return self._faixa.faixa()

    def linhas_da_tabela(self):
        if self._pilha.isHidden() or self._pilha.currentWidget() is not self._tabela:
            return []
        return [
            tuple(self._tabela.item(linha, coluna).text() for coluna in range(4))
            for linha in range(self._tabela.rowCount())
        ]

    def cor_da_celula(self, linha, coluna):
        return self._tabela.item(linha, coluna).foreground().color().name()
