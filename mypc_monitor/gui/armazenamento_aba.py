"""Aba Armazenamento (spec 2026-09-30, secao 8). So' LE e mostra: a unica
acao sobre arquivo e' abrir no Explorer (o programa nao apaga nada, spec §2)."""

import os
import subprocess
import time

from PyQt6.QtCore import QRectF, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (
    QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QProgressBar, QPushButton, QStyledItemDelegate, QStyleOptionViewItem,
    QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from mypc_monitor.armazenamento import categorias, duplicatas
from mypc_monitor.armazenamento import tipos as mod_tipos
from mypc_monitor.gui import estilo
from mypc_monitor.gui.frescor import texto_atualizado
from mypc_monitor.gui.programas_aba import formatar_bytes

MB = 1024 ** 2
GB = 1024 ** 3
INTERVALO_PROGRESSO_MS = 1000


def texto_delta(b):
    if b is None:
        return "sem histórico"
    sinal = "+" if b >= 0 else "−"
    return sinal + formatar_bytes(abs(b)) if b != 0 else "0"


def texto_foto(ts):
    if ts is None:
        return "sem foto"
    return "foto de " + time.strftime("%d/%m %H:%M", time.localtime(ts))


def texto_disco(d):
    if not d["conectado"]:
        if not d["foto_em"]:
            return f"{d['disco']} desconectado · sem foto"
        quando = time.strftime("%d/%m", time.localtime(d["foto_em"]))
        return f"{d['disco']} desconectado · sem foto desde {quando}"
    partes = [f"{d['disco']} {formatar_bytes(d['livre'])} livres de {formatar_bytes(d['total'])}"]
    if d["abaixo_limite"]:
        partes.append("abaixo do limite")
    partes.append(texto_foto(d["foto_em"]))
    if d["progresso"] is not None and d["progresso"]["estado"] == "rodando":
        partes.append(f"varrendo: {d['progresso']['arquivos']:,} arquivos".replace(",", "."))
    return " · ".join(partes)


class _BarraUso(QWidget):
    """Barra fina do espaco usado de um disco. `fracao` None = sem medida
    (disco desconectado): nao desenha barra, para nao inventar um numero."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fracao = None
        self.cor = estilo.SERIES["cpu"]
        self.setFixedHeight(6)

    def definir(self, fracao, cor):
        self.fracao = fracao
        self.cor = cor
        self.update()

    def paintEvent(self, evento):
        if self.fracao is None:
            return
        pintor = QPainter(self)
        pintor.setRenderHint(QPainter.RenderHint.Antialiasing)
        pintor.setPen(Qt.PenStyle.NoPen)
        pintor.setBrush(QColor(estilo.BORDA))
        pintor.drawRoundedRect(0, 0, self.width(), self.height(), 3, 3)
        pintor.setBrush(QColor(self.cor))
        largura = max(0.0, min(1.0, self.fracao)) * self.width()
        pintor.drawRoundedRect(QRectF(0, 0, largura, self.height()), 3, 3)
        pintor.end()


class _CartaoDisco(QWidget):
    """Um disco no visual Cockpit: texto e barra de uso num cartao."""

    def __init__(self, texto, alerta, fracao, disco=None, livre=None, parent=None):
        super().__init__(parent)
        self.setObjectName("cartao")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # Maquete Cockpit: "DISCO C:" em cima, o espaco livre em numero
        # grande, e a linha completa (foto, limite, varredura) embaixo.
        self.disco = disco
        self.titulo = QLabel(f"DISCO {disco.rstrip(':')} · LIVRE" if disco else "")
        self.titulo.setObjectName("titulo")
        self.numero = QLabel(formatar_bytes(livre) if livre is not None else "—")
        self.numero.setObjectName("valorMedio")
        # O numero grande ja' diz o livre: a linha de baixo comeca no total
        # ("de 475,9 GB · foto de ..."), sem repetir.
        prefixo = f"{disco} {formatar_bytes(livre)} livres " if livre is not None else None
        if prefixo and texto.startswith(prefixo):
            texto = texto[len(prefixo):]
        self.rotulo = QLabel(texto)
        self.rotulo.setObjectName("detalhe")
        self.rotulo.setWordWrap(True)
        if alerta:
            self.rotulo.setStyleSheet(f"color: {estilo.SERIES['alerta']}; font-weight: bold;")
            self.numero.setStyleSheet(f"color: {estilo.SERIES['alerta']};")
        self.barra = _BarraUso()
        self.barra.definir(fracao, estilo.SERIES["alerta"] if alerta else estilo.SERIES["cpu"])
        coluna = QVBoxLayout(self)
        coluna.setContentsMargins(12, 10, 12, 10)
        coluna.setSpacing(8)
        coluna.addWidget(self.titulo)
        coluna.addWidget(self.numero)
        coluna.addWidget(self.rotulo)
        coluna.addWidget(self.barra)


def _fracao_usada(d):
    if not d.get("conectado") or not d.get("total") or d.get("livre") is None:
        return None
    return 1 - d["livre"] / d["total"]


def texto_extras_da_foto(resumo):
    """Hardlinks, placeholders de nuvem e arquivos que sumiram durante a
    varredura. Foto antiga (sem as chaves) diz "nao medidos", nunca zero."""
    nuvem = resumo.get("nuvem_bytes")
    links = resumo.get("hardlink_bytes")
    sumiram = resumo.get("sumiram")
    if nuvem is None and links is None:
        return "hardlinks e arquivos só na nuvem: não medidos nesta foto"
    partes = []
    if nuvem:
        partes.append(f"{formatar_bytes(nuvem)} só na nuvem (não ocupam o disco)")
    if links:
        partes.append(f"{formatar_bytes(links)} em hardlinks (contados uma vez)")
    if sumiram:
        partes.append(f"sumiram durante a varredura: {sumiram}")
    return " · ".join(partes)


def marca_do_arquivo(arquivo):
    """Sufixo do nome na lista: hardlink e placeholder de nuvem nao ocupam o
    espaco que o tamanho sugere. nlink/nuvem None (foto antiga) = sem marca."""
    if arquivo.get("nuvem") == 1:
        return " (só na nuvem)"
    nlink = arquivo.get("nlink")
    if nlink is not None and nlink > 1:
        return f" (hardlink: {nlink} nomes, espaço contado uma vez)"
    return ""


def _abrir_no_explorer_padrao(caminho):
    """Seleciona o item no Explorer; se ele sumiu, abre o pai existente mais proximo
    (senao o Explorer abriria Documentos em silencio). Nunca levanta: roda em slot Qt."""
    try:
        if os.path.exists(caminho):
            # String pronta: o CreateProcess a recebe verbatim. Uma lista viraria
            # `"/select,C:\a b\x"` (chave inteira entre aspas) e o Explorer nao a reconhece.
            args = f'explorer /select,"{caminho}"'
        else:
            pai = os.path.dirname(caminho)
            while pai and not os.path.exists(pai) and os.path.dirname(pai) != pai:
                pai = os.path.dirname(pai)
            if not pai or not os.path.exists(pai):
                return
            args = ["explorer", pai]
        subprocess.Popen(args)
    except OSError:
        pass


def _erro(e):
    return f"erro: {type(e).__name__}: {e}"


PAPEL_FRACAO = Qt.ItemDataRole.UserRole + 1
# Cor propria da barra de uma linha (Por tipo: a cor da fatia no anel).
PAPEL_COR = Qt.ItemDataRole.UserRole + 2
LARGURA_NOME = 0.45


def fracoes(valores):
    """Fracao 0..1 de cada valor em relacao ao maior (em modulo) da lista.
    None fica None; sem maior positivo, os valores viram 0.0 (nunca divide por zero)."""
    maior = max((abs(v) for v in valores if v is not None), default=0)
    return [None if v is None else (abs(v) / maior if maior else 0.0) for v in valores]


class DelegadoBarra(QStyledItemDelegate):
    """Nome a esquerda e, na parte direita da mesma celula, uma barra fina
    proporcional com trilho -- a coluna de barra da maquete Cockpit, sem
    mudar as colunas da tabela. A fracao vem de PAPEL_FRACAO; None = sem barra."""

    PARTE_DA_BARRA = 0.42
    ALTURA = 6

    def __init__(self, parent=None, cor=None):
        super().__init__(parent)
        self.cor = cor if cor is not None else estilo.SERIES["cpu"]

    def paint(self, painter, option, index):
        fracao = index.data(PAPEL_FRACAO)
        if fracao is None:
            super().paint(painter, option, index)
            return
        largura_barra = int(option.rect.width() * self.PARTE_DA_BARRA)
        texto = QStyleOptionViewItem(option)
        texto.rect = option.rect.adjusted(0, 0, -(largura_barra + 8), 0)
        super().paint(painter, texto, index)
        trilho = QRectF(option.rect.right() - largura_barra,
                        option.rect.center().y() - self.ALTURA / 2 + 1,
                        largura_barra - 6, self.ALTURA)
        cheio = QRectF(trilho)
        cheio.setWidth(max(min(trilho.width() * float(fracao), trilho.width()), 3.0))
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(estilo.BORDA))
        painter.drawRoundedRect(trilho, 3, 3)
        painter.setBrush(QColor(index.data(PAPEL_COR) or self.cor))
        painter.drawRoundedRect(cheio, 3, 3)
        painter.restore()


class _Tabela(QTableWidget):
    """Coluna 0 comeca com ~45% da largura util; depois que o usuario arrasta o
    cabecalho, a largura dele e' respeitada."""

    def __init__(self, colunas):
        super().__init__(0, len(colunas))
        self._ajustando = False
        self._manual = False
        self.horizontalHeader().sectionResized.connect(self._ao_redimensionar)

    def _ao_redimensionar(self, coluna, _antes, _depois):
        if coluna == 0 and not self._ajustando:
            self._manual = True

    def _ajustar_coluna_0(self):
        if self._manual:
            return
        largura = int(self.viewport().width() * LARGURA_NOME)
        if largura > 0 and largura != self.columnWidth(0):
            self._ajustando = True
            self.setColumnWidth(0, largura)
            self._ajustando = False

    def resizeEvent(self, evento):
        super().resizeEvent(evento)
        self._ajustar_coluna_0()

    def showEvent(self, evento):
        super().showEvent(evento)
        self._ajustar_coluna_0()


def _tabela(colunas, com_barra=False):
    t = _Tabela(colunas)
    t.setHorizontalHeaderLabels(colunas)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    t.setAlternatingRowColors(True)
    t.setShowGrid(False)
    cabecalho = t.horizontalHeader()
    cabecalho.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    # A coluna 0 (nome) tem largura propria (~45%, arrastavel) para o tamanho ficar
    # perto do nome; o fim da tabela pega a folga.
    cabecalho.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
    for j in range(1, len(colunas)):
        cabecalho.setSectionResizeMode(j, QHeaderView.ResizeMode.ResizeToContents)
    cabecalho.setStretchLastSection(True)
    t.setTextElideMode(Qt.TextElideMode.ElideMiddle)
    if com_barra:
        t.setItemDelegateForColumn(0, DelegadoBarra(t))
    return t


def _preencher(tabela, linhas, fracoes=None, cores=None):
    tabela.setRowCount(len(linhas))
    for i, valores in enumerate(linhas):
        for j, v in enumerate(valores):
            item = QTableWidgetItem(v)
            if j == 0:
                item.setToolTip(v)
                if fracoes is not None:
                    item.setData(PAPEL_FRACAO, fracoes[i])
                if cores is not None:
                    item.setData(PAPEL_COR, cores[i])
                    item.setData(Qt.ItemDataRole.DecorationRole, QColor(cores[i]))
            tabela.setItem(i, j, item)


class _TrabalhoDuplicatas(QThread):
    progresso = pyqtSignal(int, int)
    pronto = pyqtSignal(dict)

    def __init__(self, arquivos):
        super().__init__()
        self._arquivos = arquivos
        self._cancelar = False

    def cancelar(self):
        self._cancelar = True

    def run(self):
        # O progresso e' em bytes (pode passar de 2^31): converte para MiB
        # antes de emitir, porque o sinal e a QProgressBar usam int de 32 bits.
        def ao_progredir(feitos, total):
            self.progresso.emit(feitos // MB, total // MB)

        try:
            resultado = duplicatas.procurar(self._arquivos, ao_progredir=ao_progredir,
                                            cancelado=lambda: self._cancelar)
        except Exception as e:
            resultado = {"erro": _erro(e)}
        self.pronto.emit(resultado)


class _TrabalhoLimpeza(QThread):
    pronto = pyqtSignal(dict)

    def __init__(self, modelo, chave):
        super().__init__()
        self._modelo = modelo
        self.chave = chave

    def run(self):
        try:
            resultado = self._modelo.limpeza()
        except Exception as e:
            texto = f"{type(e).__name__}: {e}"
            resultado = {"erro": texto, "grupos": [], "excecao": True}
        self.pronto.emit(resultado)


def _esperar_terminar(trabalho):
    if not trabalho.wait(5000):
        trabalho.wait()


class GraficoTipos(QWidget):
    """Anel (maquete Cockpit): cada tipo uma fatia, nas cores da paleta
    unica -- as seis primeiras fatias com cor propria, o resto em neutro --,
    comecando no topo e andando no sentido horario, com o total no meio.
    Sem dado, desenha so' o aviso."""

    RAIO = 70
    ESPESSURA = 22

    def __init__(self, parent=None):
        super().__init__(parent)
        self._fatias = []
        self._total = 0
        self.setMinimumSize(220, 200)

    def mostrar(self, por_tipo):
        self._fatias = [(t, b, f) for t, b, _n, f in mod_tipos.linhas(por_tipo) if b > 0]
        self._total = sum(b for _t, b, _f in self._fatias)
        self.update()

    def fatias(self):
        return list(self._fatias)

    def cores(self):
        return [cor_da_fatia(i) for i in range(len(self._fatias))]

    def texto_total(self):
        return mod_tipos.texto_bytes(self._total)

    def paintEvent(self, _evento):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self._fatias:
            p.setPen(QColor(estilo.TEXTO_FRACO))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       "Sem varredura com tipos ainda — use Varrer agora.")
            p.end()
            return
        cx, cy = self.width() / 2, self.height() / 2
        caixa = QRectF(cx - self.RAIO, cy - self.RAIO, 2 * self.RAIO, 2 * self.RAIO)
        # Qt: angulos em 1/16 de grau, 0 = 3 h, positivo = anti-horario.
        inicio = 90.0
        for i, (_t, _b, fracao) in enumerate(self._fatias):
            extensao = -360.0 * fracao
            caneta = QPen(QColor(cor_da_fatia(i)), self.ESPESSURA)
            caneta.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setPen(caneta)
            p.drawArc(caixa, int(inicio * 16), int(extensao * 16))
            inicio += extensao
        p.setPen(QColor(estilo.TEXTO))
        fonte = p.font()
        fonte.setPixelSize(18)
        fonte.setWeight(QFont.Weight.DemiBold)
        p.setFont(fonte)
        p.drawText(QRectF(cx - 60, cy - 20, 120, 24), Qt.AlignmentFlag.AlignCenter,
                   self.texto_total())
        fonte.setPixelSize(11)
        fonte.setWeight(QFont.Weight.Normal)
        p.setFont(fonte)
        p.setPen(QColor(estilo.TEXTO_FRACO))
        p.drawText(QRectF(cx - 60, cy + 4, 120, 18), Qt.AlignmentFlag.AlignCenter,
                   f"em {len(self._fatias)} tipos")
        p.end()


PALETA_FATIAS = ("cpu", "gpu", "memoria", "vram", "alerta")


def cor_da_fatia(indice):
    if indice < len(PALETA_FATIAS):
        return estilo.SERIES[PALETA_FATIAS[indice]]
    return estilo.SERIES["neutro"]


class AbaArmazenamento(QWidget):
    def __init__(self, conexao=None, modelo=None, abrir_no_explorer=None, relogio=None, parent=None):
        super().__init__(parent)
        self._agora = relogio if relogio is not None else time.time
        if modelo is None:
            from mypc_monitor.gui.modelo_armazenamento import ModeloArmazenamento
            modelo = ModeloArmazenamento(conexao)
        self._modelo = modelo
        self._abrir = abrir_no_explorer if abrir_no_explorer is not None else _abrir_no_explorer_padrao
        self._disco = None
        self._pasta_id = 0
        self._linhas_pastas = []
        self._trilha_ids = []
        self._grandes = []
        self._trabalho = None
        self._trabalho_limpeza = None
        self._chave_limpeza = None
        self._resultado_limpeza = None
        self._limpeza_pendente = False
        self._chave_pendente = None

        layout = QVBoxLayout(self)
        topo = QHBoxLayout()
        self._seletor = QComboBox()
        self._seletor.currentIndexChanged.connect(self._ao_escolher_disco)
        self._botao_varrer = QPushButton("Varrer agora")
        self._botao_varrer.clicked.connect(self._varrer_agora)
        topo.addWidget(QLabel("Disco:"))
        topo.addWidget(self._seletor, 1)
        topo.addWidget(self._botao_varrer)
        layout.addLayout(topo)
        self._faixa = QWidget()
        self._layout_faixa = QHBoxLayout(self._faixa)
        self._layout_faixa.setContentsMargins(0, 0, 0, 0)
        self._layout_faixa.setSpacing(8)
        self._rotulos_faixa = []
        self._cartoes_discos = []
        layout.addWidget(self._faixa)
        self._estado_varredura = QLabel()
        layout.addWidget(self._estado_varredura)

        self._sub = QTabWidget()
        layout.addWidget(self._sub, 1)
        # Rodape "atualizado as HH:MM" (auditoria 3-gui M7): a aba so' le ao
        # ser escolhida, ao reexibir a janela e na virada do dia.
        self._atualizado = QLabel()
        self._atualizado.setObjectName("detalhe")
        layout.addWidget(self._atualizado)

        resumo = QWidget()
        lr = QVBoxLayout(resumo)
        self._rotulo_resumo = QLabel()
        self._rotulo_resumo.setWordWrap(True)
        self._tabela_categorias = _tabela(("Categoria", "Tamanho", "vs. ontem", "vs. 7 dias", "vs. 30 dias"), com_barra=True)
        self._tabela_cresceram = _tabela(("Pasta que mais cresceu", "Crescimento"), com_barra=True)
        self._tabela_programas = _tabela(("Programa", "Tamanho declarado"), com_barra=True)
        lr.addWidget(self._rotulo_resumo)
        dica = QHBoxLayout()
        self._dica_resumo = QLabel(
            "Para achar onde está o espaço: clique numa categoria para ver as extensões que a "
            "formam; duplo clique numa extensão lista os maiores arquivos dela. Para navegar "
            "pelas pastas, use Pastas; para os maiores arquivos do disco, Arquivos grandes.")
        self._dica_resumo.setWordWrap(True)
        self._dica_resumo.setObjectName("detalhe")
        botao_pastas = QPushButton("Navegar nas pastas →")
        botao_pastas.clicked.connect(self._ir_para_pastas)
        botao_grandes = QPushButton("Arquivos grandes →")
        botao_grandes.clicked.connect(lambda: self._ir_para_grandes(None, None))
        dica.addWidget(self._dica_resumo, 1)
        dica.addWidget(botao_pastas)
        dica.addWidget(botao_grandes)
        lr.addLayout(dica)
        self._chaves_categorias = []
        self._detalhe = {"categoria": None, "tipo": None}
        self._tabela_categorias.currentCellChanged.connect(
            lambda linha, _c, _l, _cc: self._mostrar_detalhe_categoria(linha))
        painel = QWidget()
        lpd = QVBoxLayout(painel)
        lpd.setContentsMargins(0, 0, 0, 0)
        self._titulo_detalhe = QLabel("Clique numa categoria para ver o que há dentro dela.")
        self._titulo_detalhe.setWordWrap(True)
        self._tabela_detalhe = _tabela(("Extensão", "Espaço", "Arquivos", "O que é"), com_barra=True)
        self._tabela_detalhe.cellDoubleClicked.connect(lambda linha, _c: self._abrir_extensao(linha))
        self._botao_maiores_detalhe = QPushButton("Ver os maiores arquivos desta categoria →")
        self._botao_maiores_detalhe.clicked.connect(self._ver_maiores_do_detalhe)
        self._botao_maiores_detalhe.setEnabled(False)
        lpd.addWidget(self._titulo_detalhe)
        lpd.addWidget(self._tabela_detalhe, 1)
        lpd.addWidget(self._botao_maiores_detalhe)
        self._linhas_detalhe = []
        lado = QHBoxLayout()
        lado.addWidget(self._tabela_categorias, 1)
        lado.addWidget(painel, 1)
        lr.addLayout(lado, 2)
        lr.addWidget(self._tabela_cresceram, 1)
        lr.addWidget(QLabel("Programas por tamanho — tamanho declarado pelo instalador, "
                            "costuma ser impreciso; programas da Microsoft Store não aparecem."))
        self._rotulo_programas = QLabel()
        lr.addWidget(self._rotulo_programas)
        lr.addWidget(self._tabela_programas, 1)
        self._sub.addTab(resumo, "Resumo")

        por_tipo = QWidget()
        lt = QVBoxLayout(por_tipo)
        cabeca_t = QHBoxLayout()
        self._escopo_tipos = QComboBox()
        self._escopo_tipos.currentIndexChanged.connect(lambda _i: self._mostrar_tipos())
        self._botao_exportar_tipos = QPushButton("Exportar HTML…")
        self._botao_exportar_tipos.clicked.connect(self._exportar_tipos)
        cabeca_t.addWidget(QLabel("Mostrar:"))
        cabeca_t.addWidget(self._escopo_tipos, 1)
        cabeca_t.addWidget(self._botao_exportar_tipos)
        lt.addLayout(cabeca_t)
        self._rotulo_tipos = QLabel()
        self._rotulo_tipos.setWordWrap(True)
        lt.addWidget(self._rotulo_tipos)
        # Maquete Cockpit: o anel num cartao a esquerda, a tabela ao lado.
        self._grafico_tipos = GraficoTipos()
        cartao_anel = QWidget()
        cartao_anel.setObjectName("cartao")
        cartao_anel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        QVBoxLayout(cartao_anel).addWidget(self._grafico_tipos)
        cartao_anel.setFixedWidth(240)
        self._tabela_tipos = _tabela(("Tipo", "Espaço", "Arquivos", "%"), com_barra=True)
        lado_a_lado = QHBoxLayout()
        lado_a_lado.addWidget(cartao_anel, 0, Qt.AlignmentFlag.AlignTop)
        lado_a_lado.addWidget(self._tabela_tipos, 1)
        lt.addLayout(lado_a_lado, 1)
        self._chaves_tipos = []
        self._linhas_detalhe_tipos = []
        self._tabela_tipos.currentCellChanged.connect(
            lambda linha, _c, _l, _cc: self._mostrar_detalhe_tipo(linha))
        self._titulo_detalhe_tipos = QLabel("Clique num tipo para ver as extensões que o formam.")
        self._tabela_detalhe_tipos = _tabela(("Extensão", "Espaço", "Arquivos", "O que é"), com_barra=True)
        self._tabela_detalhe_tipos.cellDoubleClicked.connect(
            lambda linha, _c: self._abrir_extensao_do_tipo(linha))
        lt.addWidget(self._titulo_detalhe_tipos)
        lt.addWidget(self._tabela_detalhe_tipos, 1)
        self._dados_tipos = None
        self._pedir_destino = self._pedir_destino_padrao

        pastas = QWidget()
        lp = QVBoxLayout(pastas)
        self._trilha = QLabel()
        self._botao_subir = QPushButton("↑ Subir")
        self._botao_subir.clicked.connect(self._subir)
        cabeca = QHBoxLayout()
        cabeca.addWidget(self._botao_subir)
        cabeca.addWidget(self._trilha, 1)
        self._tabela_pastas = _tabela(("Nome", "Tamanho", "% do varrido", "Itens"), com_barra=True)
        self._tabela_pastas.cellDoubleClicked.connect(lambda linha, _c: self._entrar_na_linha(linha))
        lp.addLayout(cabeca)
        lp.addWidget(self._tabela_pastas)
        self._sub.addTab(pastas, "Pastas")
        self._sub.addTab(por_tipo, "Por tipo")

        grandes = QWidget()
        lg = QVBoxLayout(grandes)
        self._tabela_grandes = _tabela(("Arquivo", "Tamanho", "Categoria"), com_barra=True)
        self._filtro = QComboBox()
        self._filtro.addItem("Todas as categorias", None)
        for chave in categorias.CATEGORIAS:
            self._filtro.addItem(categorias.ROTULOS[chave], chave)
        # Conectar DEPOIS de preencher: addItem dispara currentIndexChanged.
        self._filtro.currentIndexChanged.connect(lambda _i: self._ao_mudar_categoria_grandes())
        self._filtro_extensao = None
        self._botao_limpar_extensao = QPushButton("Mostrar todas as extensões")
        self._botao_limpar_extensao.clicked.connect(lambda: self._ir_para_grandes(
            self._filtro.currentData(), None))
        self._botao_limpar_extensao.setVisible(False)
        self._tabela_grandes.cellDoubleClicked.connect(lambda linha, _c: self._abrir_grande(linha))
        self._rotulo_grandes = QLabel()
        cabeca_g = QHBoxLayout()
        cabeca_g.addWidget(self._filtro, 1)
        cabeca_g.addWidget(self._botao_limpar_extensao)
        lg.addLayout(cabeca_g)
        lg.addWidget(self._rotulo_grandes)
        lg.addWidget(self._tabela_grandes)
        lg.addWidget(QLabel("Duplo clique abre o arquivo selecionado no Explorer."))
        self._sub.addTab(grandes, "Arquivos grandes")

        limpeza = QWidget()
        ll = QVBoxLayout(limpeza)
        self._rotulo_limpeza = QLabel()
        self._rotulo_limpeza.setWordWrap(True)
        self._tabela_limpeza = _tabela(("Regra / item", "Tamanho", "Ação sugerida", "Motivo"))
        self._tabela_limpeza.cellDoubleClicked.connect(lambda linha, _c: self._abrir_limpeza(linha))
        self._linhas_limpeza = []
        botoes = QHBoxLayout()
        self._botao_duplicatas = QPushButton("Procurar duplicatas")
        self._botao_duplicatas.clicked.connect(self._procurar_duplicatas)
        self._botao_reavaliar = QPushButton("Reavaliar regras")
        self._botao_reavaliar.clicked.connect(lambda: self._carregar_limpeza(forcar=True))
        self._rotulo_duplicatas = QLabel()
        self._botao_cancelar = QPushButton("Cancelar")
        self._botao_cancelar.setEnabled(False)
        self._botao_cancelar.clicked.connect(self._cancelar_duplicatas)
        self._barra = QProgressBar()
        botoes.addWidget(self._botao_reavaliar)
        botoes.addWidget(self._botao_duplicatas)
        botoes.addWidget(self._botao_cancelar)
        botoes.addWidget(self._barra, 1)
        self._tabela_duplicatas = _tabela(("Manter", "Cópias", "Recuperável"))
        ll.addWidget(QLabel("O programa não apaga nada: duplo clique abre o item no Explorer, "
                            "e você decide lá."))
        ll.addWidget(self._rotulo_limpeza)
        ll.addWidget(self._tabela_limpeza, 2)
        ll.addLayout(botoes)
        ll.addWidget(self._rotulo_duplicatas)
        ll.addWidget(self._tabela_duplicatas, 1)
        self._sub.addTab(limpeza, "Limpeza")

        self._relogio = QTimer(self)
        self._relogio.timeout.connect(self._acompanhar_varredura)

    # ---- ciclo ----
    def _mostrar_faixa(self, itens):
        """itens: lista de (texto, alerta, fracao usada ou None). Um cartao
        por disco, lado a lado, texto vermelho e barra vermelha se alerta."""
        for cartao in self._cartoes_discos:
            self._layout_faixa.removeWidget(cartao)
            cartao.deleteLater()
        self._cartoes_discos = []
        self._rotulos_faixa = []
        for item in itens:
            cartao = _CartaoDisco(*item)
            self._layout_faixa.addWidget(cartao, 1)
            self._cartoes_discos.append(cartao)
            self._rotulos_faixa.append(cartao.rotulo)

    def _atualizar_faixa(self, discos):
        self._mostrar_faixa([
            (texto_disco(d), d["abaixo_limite"], _fracao_usada(d), d["disco"],
             d["livre"] if d["conectado"] else None)
            for d in discos])

    def atualizar(self):
        try:
            discos = self._modelo.discos()
            self._atualizar_faixa(discos)
            self._atualizado.setText(texto_atualizado(self._agora()))
        except Exception as e:
            discos = []
            self._mostrar_faixa([(_erro(e), True, None)])
            self._atualizado.setText("")
        atual = self._disco
        self._seletor.blockSignals(True)
        self._seletor.clear()
        for d in discos:
            self._seletor.addItem(d["disco"])
        if atual is None and discos:
            atual = discos[0]["disco"]
        if atual is not None:
            self._seletor.setCurrentText(atual)
        self._seletor.blockSignals(False)
        self._disco = atual
        self._pasta_id = 0
        self._carregar_disco()
        self._carregar_limpeza(chave=tuple((d["disco"], d["foto_em"]) for d in discos))
        self._acompanhar_varredura()

    def fechar(self):
        self._relogio.stop()
        if self._trabalho is not None:
            self._trabalho.cancelar()
            _esperar_terminar(self._trabalho)
        if self._trabalho_limpeza is not None:
            _esperar_terminar(self._trabalho_limpeza)
        try:
            self._modelo.fechar()
        except Exception:
            pass

    def texto_atualizado(self):
        return self._atualizado.text()

    def texto_visivel(self):
        """Todo o texto das tabelas e rotulos -- para os testes e para a prova visual."""
        partes = [r.text() for r in self._rotulos_faixa]
        partes += [self._rotulo_resumo.text(), self._rotulo_programas.text(), self._rotulo_grandes.text(),
                   self._rotulo_limpeza.text(), self._rotulo_duplicatas.text(), self._estado_varredura.text()]
        for t in (self._tabela_categorias, self._tabela_cresceram, self._tabela_programas,
                  self._tabela_pastas, self._tabela_grandes, self._tabela_limpeza):
            for i in range(t.rowCount()):
                for j in range(t.columnCount()):
                    item = t.item(i, j)
                    if item is not None:
                        partes.append(item.text())
        return "\n".join(partes)

    # ---- disco ----
    def _ao_escolher_disco(self, _indice):
        self._disco = self._seletor.currentText() or None
        self._pasta_id = 0
        self._carregar_disco()

    def _carregar_disco(self):
        disco = self._disco
        try:
            resumo = self._modelo.resumo(disco) if disco else None
            if resumo is None:
                self._rotulo_resumo.setText(f"{disco or ''}: sem foto ainda — use Varrer agora.")
                _preencher(self._tabela_categorias, [])
                _preencher(self._tabela_cresceram, [])
            else:
                extras = texto_extras_da_foto(resumo)
                self._rotulo_resumo.setText(
                    f"{texto_foto(resumo['foto_em'])} · pastas sem permissão: {resumo['sem_permissao']} · "
                    f"atalhos/junctions pulados: {resumo['pulados_reparse']}"
                    + (f" · {extras}" if extras else ""))
                cres = resumo["crescimento"]
                self._chaves_categorias = [ch for ch, _rot, _b in resumo["categorias"]]
                _preencher(self._tabela_categorias, [
                    (rot, formatar_bytes(b), texto_delta(cres[1]["categorias"].get(ch)),
                     texto_delta(cres[7]["categorias"].get(ch)), texto_delta(cres[30]["categorias"].get(ch)))
                    for ch, rot, b in resumo["categorias"]],
                    fracoes([b for _ch, _rot, b in resumo["categorias"]]))
                _preencher(self._tabela_cresceram,
                           [(c, texto_delta(d)) for c, d in resumo["cresceram"]],
                           fracoes([d for _c, d in resumo["cresceram"]]))
        except Exception as e:
            self._rotulo_resumo.setText(_erro(e))
            _preencher(self._tabela_categorias, [])
            _preencher(self._tabela_cresceram, [])
        try:
            programas = self._modelo.programas()
            _preencher(self._tabela_programas,
                       [(p["nome"], formatar_bytes(p["bytes"])) for p in programas],
                       fracoes([p["bytes"] for p in programas]))
            self._rotulo_programas.setText("")
        except Exception as e:
            self._rotulo_programas.setText(_erro(e))
            _preencher(self._tabela_programas, [])
        self._carregar_pastas()
        self._carregar_grandes()
        self._carregar_tipos()

    # ---- o que ha' dentro: extensoes e atalhos ----
    def _indice_da_sub(self, texto):
        for i in range(self._sub.count()):
            if self._sub.tabText(i) == texto:
                return i
        return -1

    def _ir_para_pastas(self):
        self._sub.setCurrentIndex(self._indice_da_sub("Pastas"))

    def _ir_para_grandes(self, categoria, extensao):
        self._filtro.blockSignals(True)
        indice = self._filtro.findData(categoria)
        self._filtro.setCurrentIndex(indice if indice >= 0 else 0)
        self._filtro.blockSignals(False)
        self._filtro_extensao = extensao
        self._carregar_grandes()
        self._sub.setCurrentIndex(self._indice_da_sub("Arquivos grandes"))

    def _ao_mudar_categoria_grandes(self):
        self._filtro_extensao = None
        self._carregar_grandes()

    def _linhas_de_extensao(self, linhas):
        return ([(l["rotulo"], formatar_bytes(l["bytes"]),
                  f"{l['arquivos']:,}".replace(",", "."), l["descricao"]) for l in linhas],
                fracoes([l["bytes"] for l in linhas]))

    def _ler_extensoes(self, disco, categoria=None, tipo=None):
        """None = o modelo nao sabe (foto antiga ou modelo sem o recurso)."""
        ler = getattr(self._modelo, "extensoes", None)
        if ler is None:
            return None
        return ler(disco, categoria=categoria, tipo=tipo)

    def _mostrar_detalhe_categoria(self, linha):
        self._linhas_detalhe = []
        _preencher(self._tabela_detalhe, [])
        if not (0 <= linha < len(self._chaves_categorias)) or not self._disco:
            self._botao_maiores_detalhe.setEnabled(False)
            return
        categoria = self._chaves_categorias[linha]
        self._detalhe = {"categoria": categoria, "tipo": None}
        rotulo = categorias.ROTULOS.get(categoria, categoria)
        self._botao_maiores_detalhe.setText(f"Ver os maiores arquivos de {rotulo} →")
        self._botao_maiores_detalhe.setEnabled(True)
        try:
            linhas = self._ler_extensoes(self._disco, categoria=categoria)
        except Exception as e:
            self._titulo_detalhe.setText(_erro(e))
            return
        if linhas is None:
            self._titulo_detalhe.setText(
                f"O que há em {rotulo} ({self._disco}): a última varredura é de antes deste "
                "recurso — use Varrer agora para ver as extensões.")
            return
        self._linhas_detalhe = linhas
        self._titulo_detalhe.setText(
            f"O que há em {rotulo} ({self._disco}): {len(linhas)} extensões, da maior para a menor. "
            "Duplo clique lista os maiores arquivos da extensão.")
        _preencher(self._tabela_detalhe, *self._linhas_de_extensao(linhas))

    def _ver_maiores_do_detalhe(self):
        self._ir_para_grandes(self._detalhe.get("categoria"), None)

    def _abrir_extensao(self, linha):
        if 0 <= linha < len(self._linhas_detalhe):
            self._ir_para_grandes(self._detalhe.get("categoria"), self._linhas_detalhe[linha]["extensao"])

    def _mostrar_detalhe_tipo(self, linha):
        self._linhas_detalhe_tipos = []
        _preencher(self._tabela_detalhe_tipos, [])
        if not (0 <= linha < len(self._chaves_tipos)):
            return
        tipo = self._chaves_tipos[linha]
        escopo = self._escopo_tipos.currentText()
        disco = None if escopo == self.TODOS_OS_DISCOS else escopo
        rotulo = mod_tipos.ROTULOS[tipo]
        try:
            linhas = self._ler_extensoes(disco, tipo=tipo)
        except Exception as e:
            self._titulo_detalhe_tipos.setText(_erro(e))
            return
        if linhas is None:
            self._titulo_detalhe_tipos.setText(
                f"{rotulo}: a última varredura é de antes deste recurso — use Varrer agora.")
            return
        self._linhas_detalhe_tipos = linhas
        self._titulo_detalhe_tipos.setText(
            f"O que há em {rotulo} ({escopo}): duplo clique lista os maiores arquivos da extensão "
            f"em {self._disco or 'disco escolhido'}.")
        _preencher(self._tabela_detalhe_tipos, *self._linhas_de_extensao(linhas))

    def _abrir_extensao_do_tipo(self, linha):
        if 0 <= linha < len(self._linhas_detalhe_tipos):
            self._ir_para_grandes(None, self._linhas_detalhe_tipos[linha]["extensao"])

    # ---- por tipo ----
    TODOS_OS_DISCOS = "Todos os discos"

    def _carregar_tipos(self):
        try:
            self._dados_tipos = self._modelo.tipos()
            self._rotulo_tipos.setText(
                "Pela extensão do arquivo, a partir da última varredura de cada disco. "
                "Arquivos só na nuvem e nomes repetidos de hardlink não somam.")
        except Exception as e:
            self._dados_tipos = None
            self._rotulo_tipos.setText(_erro(e))
        escolhido = self._escopo_tipos.currentText() or self._disco
        self._escopo_tipos.blockSignals(True)
        self._escopo_tipos.clear()
        opcoes = [self.TODOS_OS_DISCOS] + sorted((self._dados_tipos or {}).get("discos", {}))
        self._escopo_tipos.addItems(opcoes)
        if escolhido in opcoes:
            self._escopo_tipos.setCurrentText(escolhido)
        elif self._disco in opcoes:
            self._escopo_tipos.setCurrentText(self._disco)
        self._escopo_tipos.blockSignals(False)
        self._mostrar_tipos()

    def _tipos_escolhidos(self):
        dados = self._dados_tipos
        if not dados:
            return None
        escopo = self._escopo_tipos.currentText()
        if escopo == self.TODOS_OS_DISCOS:
            return dados["total"]
        return dados["discos"].get(escopo)

    def _mostrar_tipos(self):
        por_tipo = self._tipos_escolhidos()
        self._chaves_tipos = []
        _preencher(self._tabela_detalhe_tipos, [])
        if not por_tipo or not any(b for b, _n in por_tipo.values()):
            self._grafico_tipos.mostrar(mod_tipos.vazio())
            _preencher(self._tabela_tipos, [])
            return
        self._grafico_tipos.mostrar(por_tipo)
        linhas = [l for l in mod_tipos.linhas(por_tipo) if l[2] > 0]
        self._chaves_tipos = [l[0] for l in linhas]
        _preencher(self._tabela_tipos, [
            (mod_tipos.ROTULOS[t], mod_tipos.texto_bytes(b), f"{n:,}".replace(",", "."),
             f"{f * 100:.1f}%".replace(".", ","))
            for t, b, n, f in linhas], [f for *_x, f in linhas],
            [cor_da_fatia(i) for i in range(len(linhas))])

    def _pedir_destino_padrao(self, sugestao):
        caminho, _filtro = QFileDialog.getSaveFileName(
            self, "Exportar espaço por tipo", sugestao, "Página HTML (*.html)")
        return caminho or None

    def _exportar_tipos(self):
        if not self._dados_tipos:
            self._rotulo_tipos.setText("Nada para exportar: varra os discos primeiro.")
            return
        sugestao = os.path.join(os.path.expanduser("~"), "Documents", "espaco-por-tipo.html")
        destino = self._pedir_destino(sugestao)
        if not destino:
            return
        try:
            mod_tipos.exportar_html(self._dados_tipos, destino)
            self._rotulo_tipos.setText(f"Exportado para {destino}")
        except Exception as e:
            self._rotulo_tipos.setText(_erro(e))

    # ---- pastas ----
    def _carregar_pastas(self):
        try:
            dados = self._modelo.pastas(self._disco, self._pasta_id) if self._disco else None
        except Exception as e:
            self._trilha.setText(_erro(e))
            self._trilha_ids = []
            self._linhas_pastas = []
            _preencher(self._tabela_pastas, [])
            return
        if dados is None:
            self._trilha.setText("sem foto")
            self._trilha_ids = []
            self._linhas_pastas = []
            _preencher(self._tabela_pastas, [])
            return
        self._trilha.setText(" › ".join(nome for _id, nome in dados["trilha"]))
        self._trilha_ids = [i for i, _n in dados["trilha"]]
        self._linhas_pastas = dados["linhas"]
        _preencher(self._tabela_pastas, [
            (l["nome"] + marca_do_arquivo(l), formatar_bytes(l["bytes"]),
             "—" if l["fracao"] is None else f"{l['fracao'] * 100:.2f}%".replace(".", ","),
             "" if l["itens"] is None else str(l["itens"]))
            for l in self._linhas_pastas], fracoes([l["bytes"] for l in self._linhas_pastas]))

    def _entrar_na_linha(self, linha):
        if 0 <= linha < len(self._linhas_pastas):
            alvo = self._linhas_pastas[linha]
            if alvo["tipo"] == "pasta":
                self._pasta_id = alvo["id"]
                self._carregar_pastas()
            else:
                try:
                    caminho = self._modelo.caminho_da_pasta(self._disco, self._pasta_id)
                except Exception as e:
                    self._trilha.setText(_erro(e))
                    return
                if caminho is not None:
                    if alvo["tipo"] == "arquivo":
                        # Seleciona o proprio arquivo; o agregado "pequenos" abre a pasta.
                        caminho = caminho.rstrip("\\/") + "\\" + alvo["nome"]
                    self._abrir(caminho)

    def _subir(self):
        if len(self._trilha_ids) > 1:
            self._pasta_id = self._trilha_ids[-2]
            self._carregar_pastas()

    # ---- grandes ----
    def _carregar_grandes(self):
        categoria = self._filtro.currentData()
        extensao = self._filtro_extensao
        try:
            if not self._disco:
                self._grandes = []
            elif extensao is None:
                self._grandes = self._modelo.grandes(self._disco, categoria)
            else:
                self._grandes = self._modelo.grandes(self._disco, categoria, extensao=extensao)
            _preencher(self._tabela_grandes, [
                (a["caminho"] + marca_do_arquivo(a), formatar_bytes(a["bytes"]),
                 categorias.ROTULOS[a["categoria"]])
                for a in self._grandes], fracoes([a["bytes"] for a in self._grandes]))
            if extensao is None:
                self._rotulo_grandes.setText("")
            else:
                from mypc_monitor.armazenamento import extensoes as mod_ext
                self._rotulo_grandes.setText(
                    f"Só arquivos {mod_ext.rotulo(extensao)} de 1 MB ou mais em {self._disco}"
                    + (f" ({len(self._grandes)} maiores)" if self._grandes else " — nenhum encontrado"))
            self._botao_limpar_extensao.setVisible(extensao is not None)
        except Exception as e:
            self._grandes = []
            self._rotulo_grandes.setText(_erro(e))
            _preencher(self._tabela_grandes, [])

    def _abrir_grande(self, linha):
        if 0 <= linha < len(self._grandes):
            self._abrir(self._grandes[linha]["caminho"])

    # ---- limpeza ----
    def _carregar_limpeza(self, chave=None, forcar=False):
        """Avalia as regras numa thread (a foto do C: tem ~225 mil pastas) e guarda o
        resultado: so reavalia quando (disco, foto_em) muda, ou a pedido (forcar)."""
        if chave is None:
            chave = self._chave_limpeza
        if not forcar and self._resultado_limpeza is not None and chave == self._chave_limpeza:
            return
        if self._trabalho_limpeza is not None:
            self._limpeza_pendente = True
            self._chave_pendente = chave
            return
        self._rotulo_limpeza.setText("Avaliando regras…")
        t = _TrabalhoLimpeza(self._modelo, chave)
        t.pronto.connect(self._limpeza_pronta)
        t.finished.connect(self._limpeza_terminou)
        self._trabalho_limpeza = t
        t.start()

    def _limpeza_pronta(self, resultado):
        t = self._trabalho_limpeza
        if t is not None:
            if resultado.get("erro") is None:
                self._resultado_limpeza = resultado
                self._chave_limpeza = t.chave
            else:
                self._resultado_limpeza = None
                self._chave_limpeza = None
        self._mostrar_limpeza(resultado)

    def _limpeza_terminou(self):
        # So solta a referencia depois do `finished` (QThread vivo nao pode ser destruido).
        t = self._trabalho_limpeza
        if t is None or not t.isFinished():
            return
        t.wait()
        self._trabalho_limpeza = None
        if self._limpeza_pendente:
            self._limpeza_pendente = False
            chave, self._chave_pendente = self._chave_pendente, None
            self._carregar_limpeza(chave=chave, forcar=True)

    def _mostrar_limpeza(self, resultado):
        if resultado.get("excecao"):
            self._rotulo_limpeza.setText(f"erro ao avaliar as regras: {resultado['erro']}")
            self._linhas_limpeza = []
            _preencher(self._tabela_limpeza, [])
            return
        if resultado["erro"] is not None:
            self._rotulo_limpeza.setText(f"regras.json com erro — nenhuma regra rodou: {resultado['erro']}")
            self._linhas_limpeza = []
            _preencher(self._tabela_limpeza, [])
            return
        linhas, caminhos = [], []
        total = 0
        for g in resultado["grupos"]:
            if g["erro"] is not None:
                linhas.append((f"[{g['id']}] não pôde ser avaliada: {g['erro']}", "", "", ""))
                caminhos.append(None)
                continue
            extra = []
            if g["nao_identificados"]:
                extra.append(f"não identificados: {g['nao_identificados']}")
            if g["nota"]:
                extra.append(g["nota"])
            linhas.append((f"[{g['id']}] {len(g['itens'])} itens" + (" · " + " · ".join(extra) if extra else ""),
                           formatar_bytes(g["total"]), g["acao"], g["motivo"]))
            caminhos.append(None)
            total += g["total"]
            for item in g["itens"]:
                # Com observacao (hardlink, so' na nuvem, sumiu) o item fica na
                # lista mas fora do total: apagar nao libera esse espaco.
                observacao = item.get("observacao")
                linhas.append(("    " + item["caminho"], formatar_bytes(item["bytes"]), "",
                               observacao if observacao is not None else ""))
                caminhos.append(None if item["tipo"] == "pequenos" else item["caminho"])
        self._rotulo_limpeza.setText(f"Sugestões somam {formatar_bytes(total)} "
                                     "(sem hardlinks, itens só na nuvem e itens que sumiram, "
                                     "que não liberam espaço).")
        self._linhas_limpeza = caminhos
        _preencher(self._tabela_limpeza, linhas)

    def _abrir_limpeza(self, linha):
        if 0 <= linha < len(self._linhas_limpeza) and self._linhas_limpeza[linha] is not None:
            self._abrir(self._linhas_limpeza[linha])

    def _ao_progredir_duplicatas(self, feitos_mb, total_mb):
        # `total` muda entre as duas etapas e `feitos` pode passar de `total`.
        total = max(total_mb, 1)
        self._barra.setMaximum(total)
        self._barra.setValue(min(feitos_mb, total))

    def _procurar_duplicatas(self):
        if self._trabalho is not None:
            return
        self._botao_duplicatas.setEnabled(False)
        self._botao_cancelar.setEnabled(True)
        self._rotulo_duplicatas.setText("")
        try:
            arquivos = self._modelo.arquivos_para_duplicatas()
        except Exception as e:
            self._rotulo_duplicatas.setText(_erro(e))
            self._botao_duplicatas.setEnabled(True)
            self._botao_cancelar.setEnabled(False)
            return
        t = _TrabalhoDuplicatas(arquivos)
        t.progresso.connect(self._ao_progredir_duplicatas)
        t.pronto.connect(self._duplicatas_prontas)
        t.finished.connect(self._duplicatas_terminou)
        self._trabalho = t
        t.start()

    def _cancelar_duplicatas(self):
        if self._trabalho is not None:
            self._trabalho.cancelar()

    def _duplicatas_prontas(self, resultado):
        if resultado.get("erro") is not None:
            self._rotulo_duplicatas.setText(resultado["erro"])
            return
        linhas = [(g["manter"], "\n".join(g["copias"]), formatar_bytes(g["recuperavel"]))
                  for g in resultado["grupos"]]
        if resultado["cancelado"]:
            linhas.insert(0, ("(cancelado — mostrando só os grupos já confirmados)", "", ""))
        if resultado["nao_comparados"]:
            linhas.append((f"não comparados: {len(resultado['nao_comparados'])}", "", ""))
        if resultado["descartados"]:
            linhas.append((f"mudaram ou sumiram desde a foto: {len(resultado['descartados'])}", "", ""))
        if resultado.get("hardlinks"):
            linhas.append(("hardlinks (o mesmo arquivo com outro nome, não são cópias): "
                           f"{len(resultado['hardlinks'])}", "", ""))
        if resultado.get("na_nuvem"):
            linhas.append((f"só na nuvem, não lidos: {len(resultado['na_nuvem'])}", "", ""))
        if resultado.get("excluidos_categoria"):
            linhas.append((f"sistema e programas fora da busca: {resultado['excluidos_categoria']}", "", ""))
        _preencher(self._tabela_duplicatas, linhas)

    def _duplicatas_terminou(self):
        # So solta a referencia depois do `finished`: soltar antes destruiria um
        # QThread ainda rodando (abort do Qt).
        t = self._trabalho
        if t is not None and t.isFinished():
            t.wait()
            self._trabalho = None
            self._botao_duplicatas.setEnabled(True)
            self._botao_cancelar.setEnabled(False)

    # ---- varredura ----
    def _varrer_agora(self):
        try:
            self._modelo.varrer_agora()
        except Exception as e:
            self._estado_varredura.setText(_erro(e))
            return
        self._acompanhar_varredura()

    def _acompanhar_varredura(self):
        try:
            self._acompanhar_varredura_sem_guarda()
        except Exception as e:
            self._estado_varredura.setText(_erro(e))

    def _acompanhar_varredura_sem_guarda(self):
        varrendo = self._modelo.varrendo()
        self._botao_varrer.setEnabled(not varrendo)
        ultimo = self._modelo.ultimo_pedido()
        if varrendo:
            self._estado_varredura.setText("Varredura em andamento…")
            if not self._relogio.isActive():
                self._relogio.start(INTERVALO_PROGRESSO_MS)
            self._atualizar_faixa(self._modelo.discos())
            return
        if self._relogio.isActive():
            self._relogio.stop()
            self.atualizar()
            return
        if ultimo is None:
            self._estado_varredura.setText("Nenhuma varredura ainda.")
        elif ultimo["estado"] == "com_erro":
            self._estado_varredura.setText(f"Última varredura com erro: {ultimo['erro']}")
        else:
            self._estado_varredura.setText(f"Última varredura: {ultimo['estado']}")
