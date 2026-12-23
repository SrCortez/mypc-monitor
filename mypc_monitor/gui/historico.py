"""Aba Historico: curvas de sensores de qualquer periodo.

Le do banco, ao contrario da aba Ao vivo. A resolucao (bruto de 5 s ou
resumo por minuto) e' escolhida pelo modelo conforme o periodo pedido.
"""

import bisect
import time

import pyqtgraph as pg
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget,
)

from mypc_monitor import local
from mypc_monitor.gui import estilo
from mypc_monitor.gui.componentes import Pilulas
from mypc_monitor.gui.frescor import texto_atualizado
from mypc_monitor.gui.modelo_historico import (
    PERIODOS, TOP_PROCESSOS_HISTORICO, ModeloHistorico, trecho_do_ponto,
)
from mypc_monitor.gui.processos_painel import PainelProcessos

# Visual Cockpit (09/12/2026): a mesma cor por peca em todo o programa. Por
# isso % e °C nao dividem o grafico: no mesmo desenho, com a mesma cor, se
# embaralhavam (visto na prova visual). Temperatura tem grafico proprio.
CORES = {
    "cpu_uso": estilo.SERIES["cpu"],
    "cpu_temp": estilo.SERIES["cpu"],
    "gpu_uso": estilo.SERIES["gpu"],
    "gpu_temp": estilo.SERIES["gpu"],
}
TEMPERATURAS = ("cpu_temp", "gpu_temp")

ROTULOS = {
    "cpu_uso": "CPU %",
    "cpu_temp": "CPU °C",
    "gpu_uso": "GPU %",
    "gpu_temp": "GPU °C",
}

TRACO = "—"

FORMATO_INSTANTE = {
    "5s": "%d/%m %H:%M:%S",
    "1min": "%d/%m %H:%M",
}

# So a HORA, sem a data -- e' o formato do FIM de um intervalo reduzido. O
# rodape ja mostrou a data no INICIO; repeti-la no fim so' ocuparia espaco.
FORMATO_HORA_FIM = {
    "5s": "%H:%M:%S",
    "1min": "%H:%M",
}

# O passo cru de cada resolucao, para comparar com `janela_s` e saber se
# houve reducao (Emenda de 12/09/2026, spec 6.5).
PASSO_RESOLUCAO = {
    "5s": 5.0,
    "1min": 60.0,
}

SUFIXOS = {
    "cpu_uso": "%",
    "cpu_temp": "°C",
    "gpu_uso": "%",
    "gpu_temp": "°C",
}

CONVITE_PROCESSOS = "passe o mouse no gráfico para ver quem estava consumindo"
SEM_REGISTRO_PROCESSOS = "sem registro de processos neste trecho"


# O `DateAxisItem` do pyqtgraph escreve dia da semana e mes pelo `strftime`
# do processo, que fica em ingles ("Thu 17", "Dec"): achado do dono em
# 23/12/2026. Traduzir o texto pronto vale em qualquer idioma do Windows.
_DATA_EM_PORTUGUES = {
    "Mon": "seg", "Tue": "ter", "Wed": "qua", "Thu": "qui", "Fri": "sex",
    "Sat": "sáb", "Sun": "dom",
    "Jan": "jan", "Feb": "fev", "Mar": "mar", "Apr": "abr", "May": "mai",
    "Jun": "jun", "Jul": "jul", "Aug": "ago", "Sep": "set", "Oct": "out",
    "Nov": "nov", "Dec": "dez",
}


def traduzir_data(texto):
    return " ".join(_DATA_EM_PORTUGUES.get(parte, parte) for parte in texto.split(" "))


class EixoData(pg.DateAxisItem):
    def tickStrings(self, values, scale, spacing):
        return [traduzir_data(t) for t in super().tickStrings(values, scale, spacing)]


def indice_mais_proximo(instantes, x):
    """Indice do instante mais proximo de `x`, ou None se a lista e' vazia.

    Empate exato fica com o PRIMEIRO dos dois, por decisao: "a que der"
    faria a linha piscar entre dois pontos com o mouse parado.
    """
    if not instantes:
        return None
    posicao = bisect.bisect_left(instantes, x)
    if posicao == 0:
        return 0
    if posicao == len(instantes):
        return len(instantes) - 1
    antes, depois = instantes[posicao - 1], instantes[posicao]
    return posicao - 1 if (x - antes) <= (depois - x) else posicao


def _numero(valor, sufixo):
    """`—` para ausencia, numero para zero.

    NUNCA `if not valor`: um sensor que leu 0% e' um fato medido, e o falsy
    o transformaria em "nao sei". Buraco desenhado chega como NaN (a aba
    converte None para NaN por causa do `connect="finite"`); curva mais
    curta chega como None. Os dois sao ausencia.
    """
    if valor is None or valor != valor:  # None ou NaN
        return TRACO
    return f"{valor:.0f}{sufixo}"


def texto_do_ponto(instante, valores, resolucao, janela_s=None, ate=None):
    """A linha do rodape com o instante e os quatro valores daquele ponto.

    O instante mostra segundos na resolucao de 5 s e para no minuto na de 1
    min: `07:12` numa serie de 5 s esconderia doze amostras atras do mesmo
    rotulo, e `07:12:00` numa de 1 min prometeria precisao que o resumo por
    minuto nao tem.

    `janela_s` (Emenda de 12/09/2026, spec 6.5): quanto tempo o ponto
    desenhado cobre. Com `None`, o comportamento e' o de antes da emenda --
    quem ainda chama com tres argumentos nao pode ver o formato mudar.
    Quando houve reducao (`janela_s` maior que o passo cru da resolucao), o
    instante vira um INTERVALO e o rodape marca `pico`, porque o valor
    mostrado e' o pico do balde, nao uma leitura naquele instante exato. Na
    resolucao de 1 min o rodape marca `pico` mesmo SEM reducao, porque o
    modelo ja le as colunas `_pico` -- o valor sempre foi um pico, so' o
    cursor nunca tinha dito isso.

    `ate` (auditoria 3-gui I1, 23/10/2026): o FIM do trecho que o ponto
    reduzido cobre, vindo de `trecho_do_ponto` -- o mesmo que o painel de
    processos usa. Sem ele o fim era `instante + janela_s`, uma media
    global: num ponto antes de um vao, o rodape dizia "19/10 19:12-19:15 ·
    pico 90%" com o pico as 21/10 19:15, dois dias depois. `None` mantem a
    conta antiga, para quem chama sem o trecho. O fim ganha a data quando
    cai noutro dia local, como no cabecalho dos processos.
    """
    formato = FORMATO_INSTANTE.get(resolucao, FORMATO_INSTANTE["1min"])
    quando = time.strftime(formato, time.localtime(instante))
    if janela_s is not None:
        passo = PASSO_RESOLUCAO.get(resolucao, PASSO_RESOLUCAO["1min"])
        reduzido = janela_s > passo
        marca_pico = reduzido or resolucao == "1min"
        if reduzido:
            fim_s = ate if ate is not None else instante + janela_s
            fim = _formatar_fim(instante, fim_s, resolucao)
            quando = f"{quando}–{fim} · pico"
        elif marca_pico:
            quando = f"{quando} · pico"
    # Peca que o `local.json` diz que a maquina nao tem sai do rodape.
    sem_sensor = local.campos_sem_sensor()
    pecas = []
    for nome, campos in (("CPU", ("cpu_uso", "cpu_temp")),
                         ("GPU", ("gpu_uso", "gpu_temp"))):
        numeros = [_numero(valores.get(c), SUFIXOS[c])
                   for c in campos if c not in sem_sensor]
        if numeros:
            pecas.append(f"{nome} {' · '.join(numeros)}")
    return f"{quando}   {'   ·   '.join(pecas)}"


def _formatar_fim(desde, ate, resolucao):
    """O fim de um trecho: so' a hora quando cai no MESMO dia local do
    inicio, e com a data quando nao.

    O trecho de um ponto que atravessa um desligamento vai ate o proximo
    ponto real (achado 1 da revisao do ramo), e com isso trechos que
    atravessam a noite sao comuns: "10/09 22:00–08:03" pareceria voltar no
    tempo.
    """
    local_desde = time.localtime(desde)
    local_ate = time.localtime(ate)
    if local_desde[:3] == local_ate[:3]:
        formato_fim = FORMATO_HORA_FIM.get(resolucao, FORMATO_HORA_FIM["1min"])
    else:
        formato_fim = FORMATO_INSTANTE.get(resolucao, FORMATO_INSTANTE["1min"])
    return time.strftime(formato_fim, local_ate)


def texto_sem_registro(desde, ate, resolucao):
    """O rodape sobre um marcador de buraco (auditoria 3-gui M4).

    O marcador nao e' ponto medido: mostrar "19:12–19:15 · pico CPU —"
    sugeria minutos de leitura que nao existem. `ate` e' o proximo ponto
    REAL, como `trecho_do_ponto` devolve, e sempre leva a data: um vao e'
    justamente o caso em que o dia costuma mudar.
    """
    formato = FORMATO_INSTANTE.get(resolucao, FORMATO_INSTANTE["1min"])
    inicio = time.strftime(formato, time.localtime(desde))
    fim = time.strftime(formato, time.localtime(ate))
    return f"sem registro de {inicio} a {fim}"


# Fim do corte de CPU por processo: 17/10/2026 10:13:43 (horario local desta
# maquina), primeiro dado gravado depois do merge de `PDH_FMT_NOCAP100` e do
# reinicio do coletor. Antes disto, `processos_5s` tem cada processo cortado
# em 100 por instancia -- um nucleo, 8,3% da maquina com 12 nucleos logicos
# (ver CLAUDE.md, armadilha do `PDH_FMT_NOCAP100`). Em epoch, e nao data
# montada no fuso de quem roda: o instante e' um fato desta maquina.
INICIO_CPU_SEM_CORTE = 1792242823


def aviso_de_cpu_cortada(desde):
    """O que o cabecalho dos processos precisa dizer quando o trecho comeca
    antes do fim do corte (auditoria 3-gui I5), ou "" a partir dele.

    Sem isto, 16/10 -- o dia da investigacao "CPU sem dono" -- mostrava
    "ffmpeg 7,5%" como se fosse medida, e uma soma por nome de instancias
    cortadas aparecia como "python 133%".
    """
    if desde >= INICIO_CPU_SEM_CORTE:
        return ""
    limite = time.strftime(
        "%d/%m/%Y %H:%M", time.localtime(INICIO_CPU_SEM_CORTE)
    )
    return f"CPU por processo cortada em 1 núcleo (8,3%) até {limite}"


def texto_cabecalho_processos(desde, ate, resolucao, leituras):
    """O trecho que a media cobre e quantas leituras entraram nela.

    "media" no texto e' de proposito: o valor e' um PISO (o coletor guarda so
    o top 5 de cada leitura), e ninguem deve le-lo como leitura exata.
    """
    formato = FORMATO_INSTANTE.get(resolucao, FORMATO_INSTANTE["1min"])
    inicio = time.strftime(formato, time.localtime(desde))
    fim = _formatar_fim(desde, ate, resolucao)
    plural = "leitura" if leituras == 1 else "leituras"
    return f"processos · média {inicio}–{fim} · {leituras} {plural}"


class AbaHistorico(QWidget):
    def __init__(self, conexao, modelo=None, relogio=None, parent=None):
        super().__init__(parent)
        self._modelo = modelo if modelo is not None else ModeloHistorico(conexao)
        self._agora = relogio if relogio is not None else time.time
        # Instante da ultima carga boa -- o rodape diz "atualizado as HH:MM".
        self._carregado_em = None
        self.periodo_atual = PERIODOS[0][1]

        self._seletor = Pilulas()  # mesma API da lista (componentes.py)
        for rotulo, duracao in PERIODOS:
            self._seletor.addItem(rotulo, duracao)
        self._seletor.currentIndexChanged.connect(self._ao_escolher)

        self._rodape = QLabel("")
        self._rodape.setObjectName("detalhe")

        self._processos = PainelProcessos(
            linhas=TOP_PROCESSOS_HISTORICO, rotular_nao_medido=True
        )
        self._processos.limpar(CONVITE_PROCESSOS)
        # Indice do ultimo ponto consultado: `sigMouseMoved` dispara a cada
        # pixel, e o painel so' consulta o banco quando o PONTO muda.
        self._indice_processos = None

        # `axisItems` com o eixo de data: sem isto o eixo X mostra o epoch
        # cru, e um grafico de 30 dias fica com "1.78865e+09" repetido de
        # ponta a ponta -- ilegivel justamente na aba cujo assunto e' QUANDO
        # as coisas aconteceram. Conferido na tela: era assim nas quatro
        # capturas da primeira rodada.
        self._plot = pg.PlotWidget(
            axisItems={"bottom": EixoData(orientation="bottom")}
        )
        self._plot.setMouseEnabled(x=True, y=False)
        self._plot.setMenuEnabled(False)
        self._plot.showGrid(y=True, alpha=0.15)
        self._plot.setLabel("left", "uso %")
        # Temperatura: mesmo eixo do tempo (ligado ao de cima), Y proprio.
        self._plot_temp = pg.PlotWidget(
            axisItems={"bottom": EixoData(orientation="bottom")}
        )
        self._plot_temp.setMouseEnabled(x=True, y=False)
        self._plot_temp.setMenuEnabled(False)
        self._plot_temp.showGrid(y=True, alpha=0.15)
        self._plot_temp.setLabel("left", "°C")
        self._plot_temp.setXLink(self._plot)

        # Legenda fora do grafico: a do pyqtgraph fica DENTRO da area de
        # desenho e, no periodo de 30 dias, cobria as curvas.
        legenda = QHBoxLayout()
        sem_sensor = local.campos_sem_sensor()
        for chave in CORES:
            if chave in sem_sensor:
                continue
            item = QLabel(f'<span style="color:{CORES[chave]}">━━</span> {ROTULOS[chave]}')
            item.setObjectName("detalhe")
            legenda.addWidget(item)
        legenda.addStretch()

        self._curvas = {}
        for chave in CORES:
            destino = self._plot_temp if chave in TEMPERATURAS else self._plot
            self._curvas[chave] = destino.plot(
                [], [], pen=pg.mkPen(CORES[chave], width=2)
            )
        self._desenhados = {chave: [] for chave in CORES}
        self._instantes = []
        # Instantes desenhados que sao marcadores de buraco, nao pontos reais.
        self._marcadores = set()
        self._erro = None
        self._linha = pg.InfiniteLine(
            angle=90, movable=False, pen=pg.mkPen(estilo.TEXTO_FRACO, width=1)
        )
        self._linha.setVisible(False)
        # `ignoreBounds=True`: sem isto a linha entra no calculo do
        # enquadramento automatico. Medido: `InfiniteLine.dataBounds(0)` (eixo
        # X) e' `None` -- em X a linha nao tem limite nenhum. O efeito real e'
        # no eixo Y, onde `dataBounds(1)` devolve `(0, 0)` e o enquadramento
        # passaria a ser obrigado a incluir o zero.
        self._plot.addItem(self._linha, ignoreBounds=True)
        self._linha_temp = pg.InfiniteLine(
            angle=90, movable=False, pen=pg.mkPen(estilo.TEXTO_FRACO, width=1)
        )
        self._linha_temp.setVisible(False)
        self._plot_temp.addItem(self._linha_temp, ignoreBounds=True)
        self._plot.scene().sigMouseMoved.connect(
            lambda pos: self._ao_mover_mouse(pos, self._plot))
        self._plot_temp.scene().sigMouseMoved.connect(
            lambda pos: self._ao_mover_mouse(pos, self._plot_temp))
        # `sigMouseMoved` NAO dispara quando o mouse sai do widget -- medido.
        # Sem este filtro a linha ficaria congelada no ultimo ponto para
        # sempre, e o rodape nunca voltaria ao texto de resolucao.
        self._plot.installEventFilter(self)
        self._plot_temp.installEventFilter(self)

        topo = QHBoxLayout()
        topo.addWidget(QLabel("Período"))
        topo.addWidget(self._seletor)
        topo.addStretch()
        # 7 e 30 dias: o grafico pode abrir mostrando so' o trecho mais
        # recente, e o dono achou que o historico tinha sumido (23/12/2026).
        self._dica_arrastar = QLabel(
            "Arraste o gráfico para os lados para ver os dias anteriores "
            "· a roda do mouse aproxima e afasta")
        self._dica_arrastar.setObjectName("detalhe")
        self._dica_arrastar.setVisible(False)
        topo.addWidget(self._dica_arrastar)

        raiz = QVBoxLayout(self)
        raiz.addLayout(topo)
        raiz.addLayout(legenda)
        raiz.addWidget(self._plot, 3)
        raiz.addWidget(self._plot_temp, 2)
        raiz.addWidget(self._rodape, 0)
        raiz.addWidget(self._processos, 0)

    def trocar_periodo(self, duracao_s):
        self.periodo_atual = duracao_s
        self._dica_arrastar.setVisible(duracao_s >= 7 * 86400)
        for indice in range(self._seletor.count()):
            if self._seletor.itemData(indice) == duracao_s:
                self._seletor.setCurrentIndex(indice)
                break
        self.atualizar()
        # Depois de arrastar o grafico, o pyqtgraph deixa de enquadrar sozinho
        # e a troca de periodo abria na faixa antiga: em 6 h, a vista de 24 h,
        # vazia (achado do dono, 23/12/2026). Trocar de periodo mostra a
        # janela inteira dele; recarregar no mesmo periodo nao mexe na vista.
        agora = self._agora()
        self._plot.setXRange(agora - duracao_s, agora, padding=0)

    def atualizar(self):
        try:
            self._modelo.carregar(self.periodo_atual)
        except Exception as erro:
            # Achado 2 da revisao final: guardar so' o texto e retornar aqui
            # deixava a linha visivel e a serie do periodo ANTERIOR na tela,
            # com `resolucao_atual` ja trocada para a nova -- rotulando dado
            # velho com resolucao nova. `_erro` fica em `self` e
            # `_montar_rodape` o devolve enquanto nao houver leitura boa, o
            # que protege o aviso de ser apagado tanto por `sair_do_grafico`
            # quanto pelo `sigMouseMoved`, que dispara a cada pixel do mouse.
            self._erro = str(erro)
            self._instantes = []
            self._marcadores = set()
            self._desenhados = {chave: [] for chave in CORES}
            for curva in self._curvas.values():
                curva.setData([], [])
            self._linha.setVisible(False)
            self._indice_processos = None
            self._processos.limpar(CONVITE_PROCESSOS)
            self._rodape.setText(self._montar_rodape())
            return
        self._erro = None
        self._carregado_em = self._agora()
        series = self._modelo.series()
        for chave, curva in self._curvas.items():
            instantes = [instante for instante, _ in series[chave]]
            # None nao interrompe a linha; NaN sim, com connect="finite".
            valores = [
                float("nan") if valor is None else valor
                for _, valor in series[chave]
            ]
            self._desenhados[chave] = valores
            curva.setData(instantes, valores, connect="finite")
        # A serie mais longa e' a linha do tempo: o `ModeloFalso` dos testes,
        # e um dia o modelo real, podem trazer curvas de tamanhos diferentes.
        mais_longa = max(series.values(), key=len, default=[])
        self._instantes = [instante for instante, _ in mais_longa]
        self._marcadores = set(self._modelo.marcadores)
        # `sair_do_grafico` faz as duas coisas: esconde a linha, que pode
        # estar sobre um instante do periodo ANTIGO, e repoe o rodape.
        self.sair_do_grafico()

    def valores_desenhados(self, chave):
        return list(self._desenhados[chave])

    def texto_rodape(self):
        return self._rodape.text()

    def mover_cursor_para(self, x):
        """Gruda a linha no ponto real mais proximo de `x` e mostra os
        valores DELE no rodape. E' a costura que os testes acionam sem
        mouse, no mesmo padrao de `trocar_periodo`."""
        indice = indice_mais_proximo(self._instantes, x)
        if indice is None:
            self.sair_do_grafico()
            return
        instante = self._instantes[indice]
        self._linha.setPos(instante)
        self._linha.setVisible(True)
        self._linha_temp.setPos(instante)
        self._linha_temp.setVisible(True)
        # O rodape usa o MESMO trecho que o painel de processos (auditoria
        # 3-gui I1): antes ele dizia `instante + janela_s` e, num ponto
        # antes de um vao, atribuia o pico ao horario errado -- ate dois
        # dias de erro, com o painel logo abaixo mostrando outro intervalo.
        _desde, ate = trecho_do_ponto(
            self._instantes, indice, self._modelo.janela_s, self._marcadores
        )
        if instante in self._marcadores:
            texto = texto_sem_registro(
                instante, ate, self._modelo.resolucao_atual
            )
        else:
            texto = texto_do_ponto(
                instante,
                self._valores_no_indice(indice),
                self._modelo.resolucao_atual,
                self._modelo.janela_s,
                ate=ate,
            )
        self._rodape.setText(texto)
        if indice != self._indice_processos:
            self._indice_processos = indice
            self._mostrar_processos(indice)

    def sair_do_grafico(self):
        self._linha.setVisible(False)
        self._linha_temp.setVisible(False)
        self._rodape.setText(self._montar_rodape())
        self._indice_processos = None
        self._processos.limpar(CONVITE_PROCESSOS)

    def linha_visivel(self):
        return self._linha.isVisible()

    def texto_processos(self):
        return self._processos.texto()

    def texto_cabecalho_processos(self):
        return self._processos.texto_cabecalho()

    def _mostrar_processos(self, indice):
        """Quem consumiu no trecho do ponto. Uma falha aqui fica no painel:
        o cursor e o rodape ja foram atualizados e continuam valendo."""
        # O marcador de buraco nao e' ponto medido: o trecho "dele" seria o
        # fim do balde anterior mais o vao, e o que ele mostraria pertence ao
        # ponto real anterior. Sem consulta.
        if self._instantes[indice] in self._marcadores:
            self._processos.limpar(SEM_REGISTRO_PROCESSOS)
            return
        desde, ate = trecho_do_ponto(
            self._instantes, indice, self._modelo.janela_s, self._marcadores
        )
        try:
            resumo = self._modelo.processos_entre(desde, ate)
        except Exception as erro:
            self._processos.limpar(f"falha ao ler os processos -- {erro}")
            return
        if resumo["leituras"] == 0:
            self._processos.limpar(SEM_REGISTRO_PROCESSOS)
            return
        cabecalho = texto_cabecalho_processos(
            desde, ate, self._modelo.resolucao_atual, resumo["leituras"]
        )
        aviso = aviso_de_cpu_cortada(desde)
        if aviso:
            cabecalho = f"{cabecalho} · {aviso}"
        self._processos.atualizar(resumo, cabecalho=cabecalho)

    def posicao_da_linha(self):
        return self._linha.value()

    def _valores_no_indice(self, indice):
        """Indexa as QUATRO curvas com o mesmo indice. Curva mais curta da
        `None`, que vira `—` -- uma coluna de tracos e' visivel, e uma
        divergencia de tamanho nao deve passar em silencio."""
        return {
            chave: (desenhados[indice] if indice < len(desenhados) else None)
            for chave, desenhados in self._desenhados.items()
        }

    def _ao_mover_mouse(self, pos, plot=None):
        grafico = (plot or self._plot).getPlotItem()
        if not grafico.sceneBoundingRect().contains(pos):
            self.sair_do_grafico()
            return
        self.mover_cursor_para(grafico.vb.mapSceneToView(pos).x())

    def eventFilter(self, objeto, evento):
        if objeto in (self._plot, self._plot_temp) and evento.type() == QEvent.Type.Leave:
            self.sair_do_grafico()
        return False

    def _montar_rodape(self):
        if self._erro is not None:
            return f"falha ao ler o histórico -- {self._erro}"
        if not self._modelo.pontos:
            texto = "sem dado neste período"
        else:
            texto = (
                f"resolução {self._modelo.resolucao_atual} · "
                f"{self._modelo.pontos} pontos"
            )
        if self._carregado_em is not None:
            texto = f"{texto} · {texto_atualizado(self._carregado_em)}"
        return texto

    def _ao_escolher(self, indice):
        self.trocar_periodo(self._seletor.itemData(indice))
