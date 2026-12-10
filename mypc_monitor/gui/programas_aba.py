"""Aba Programas: tempo de uso, CPU e rede por programa (spec 2026-09-18, secao 6)."""

import time

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox, QHBoxLayout, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from mypc_monitor.gui.frescor import texto_atualizado
from mypc_monitor.gui.modelo_programas import ModeloProgramas
from mypc_monitor.gui.modelo_sessoes import SEGUNDOS_POR_DIA, meia_noite
from mypc_monitor.gui.sessoes_aba import formatar_horas

TRACO = "—"
from mypc_monitor.gui import estilo  # noqa: E402
from mypc_monitor.gui.componentes import Pilulas  # noqa: E402

COLUNAS = ("Programa", "Em uso", "CPU (estimativa)", "Rede")
MAXIMO_DE_LINHAS = 40
DIAS_INDIVIDUAIS = 14
MB = 1024 ** 2
GB = 1024 ** 3


def formatar_bytes(n):
    if n is None:
        return TRACO
    if n == 0:
        return "0 MB"
    if n < MB:
        return "<1 MB"
    if n < GB:
        return f"{n / MB:.0f} MB"
    return f"{n / GB:.1f} GB".replace(".", ",")


def texto_uso(linha):
    if linha["uso_s"] is None:
        return TRACO
    texto = formatar_horas(linha["uso_s"])
    if linha["origens"] == {"srum"}:
        return f"{texto} (SRUM)"
    if "srum" in linha["origens"]:
        return f"{texto} (parte SRUM)"
    return texto


def texto_cpu(linha):
    if linha["cpu_nucleo_h"] is None:
        return TRACO
    return f"{linha['cpu_nucleo_h']:.1f} h".replace(".", ",")


def texto_importacao(ultima):
    if ultima is None:
        return "SRUM ainda não importado"
    quando = time.strftime("%d/%m %H:%M", time.localtime(ultima["inicio"]))
    if ultima["estado"] == "quarentena":
        return f"SRUM em quarentena desde {quando} ({ultima['etapa']}) -- {ultima['motivo']}"
    if ultima["estado"] == "rodando":
        return f"SRUM: importação em andamento desde {quando}"
    return f"SRUM importado em {quando} · {ultima['horas']} horas"


def texto_cobertura(dias_medidos, dias_do_periodo):
    """Quando o periodo tem dias sem medicao nenhuma, o total nao pode passar
    por um numero de 30/60 dias quando so' uma fatia foi de fato medida --
    a armadilha "zero que na verdade e' 'nao medimos'", em outra forma."""
    if dias_medidos == 0:
        return "sem medição de uso neste período"
    if dias_medidos < dias_do_periodo:
        return f"uso medido em {dias_medidos} de {dias_do_periodo} dias do período -- o total cobre só esses dias"
    return ""


def texto_cabecalho(primeiro_foco):
    explicacao = ("SRUM: segundos com entrada no programa -- mede menos que o coletor, "
                  "que conta 5 min sem entrada como uso. CPU em horas de núcleo a 3,7 GHz.")
    if primeiro_foco is None:
        return f"Em uso = programa na frente com a máquina em uso. O coletor ainda não mediu; tudo vem do {explicacao}"
    quando = time.strftime("%d/%m %H:%M", time.localtime(primeiro_foco))
    return (f"Em uso = programa na frente com a máquina em uso, medido pelo coletor desde {quando}; "
            f"antes disso, pelo {explicacao}")


def periodos(agora):
    """`[(rotulo, desde, ate)]`: hoje, ontem, os dias anteriores um a um, e os
    ultimos 7 e 30 dias. Dia de 86.400 s -- a mesma aproximacao (e divida de
    horario de verao) da aba Sessoes."""
    hoje = meia_noite(agora)
    lista = [("Hoje", hoje, agora), ("Ontem", hoje - SEGUNDOS_POR_DIA, hoje)]
    for dias_atras in range(2, DIAS_INDIVIDUAIS):
        inicio = hoje - dias_atras * SEGUNDOS_POR_DIA
        lista.append((time.strftime("%d/%m", time.localtime(inicio)), inicio, inicio + SEGUNDOS_POR_DIA))
    lista.append(("Últimos 7 dias", agora - 7 * SEGUNDOS_POR_DIA, agora))
    lista.append(("Últimos 30 dias", agora - 30 * SEGUNDOS_POR_DIA, agora))
    return lista


class AbaProgramas(QWidget):
    def __init__(self, conexao, modelo=None, relogio=None, parent=None):
        super().__init__(parent)
        self._modelo = modelo if modelo is not None else ModeloProgramas(conexao)
        self._relogio = relogio if relogio is not None else time.time
        self._indice = 0

        self._seletor = Pilulas()  # mesma API da lista (componentes.py)
        for rotulo, _desde, _ate in periodos(self._relogio()):
            self._seletor.addItem(rotulo)
        self._seletor.currentIndexChanged.connect(self.trocar_periodo)
        # Maquete Cockpit: poucas pilulas. Os dias soltos (indices 2 ate' o
        # penultimo-1) somem das pilulas e vao para a lista "Outro dia".
        self._dias_soltos = list(range(2, self._seletor.count() - 2))
        self._outro_dia = QComboBox()
        self._outro_dia.addItem("Outro dia…")
        for indice in self._dias_soltos:
            self._seletor.botao(indice).setVisible(False)
            self._outro_dia.addItem(self._seletor.itemText(indice), indice)
        self._outro_dia.currentIndexChanged.connect(self._escolher_outro_dia)

        self._cabecalho = QLabel("")
        self._cabecalho.setObjectName("detalhe")
        self._cabecalho.setWordWrap(True)
        self._cobertura = QLabel("")
        self._cobertura.setObjectName("detalhe")
        self._cobertura.setWordWrap(True)
        self._rodape = QLabel("")
        self._rodape.setObjectName("detalhe")

        self._tabela = QTableWidget(0, len(COLUNAS))
        self._tabela.setHorizontalHeaderLabels(COLUNAS)
        self._tabela.verticalHeader().setVisible(False)
        self._tabela.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self._tabela.horizontalHeader().setStretchLastSection(True)
        self._tabela.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._tabela.setShowGrid(False)
        self._tabela.setAlternatingRowColors(True)
        # Import aqui: armazenamento_aba importa formatar_bytes deste modulo.
        from mypc_monitor.gui.armazenamento_aba import DelegadoBarra
        # Maquete Cockpit: barra do tempo na frente, em violeta, ao lado do nome.
        self._tabela.setItemDelegateForColumn(
            0, DelegadoBarra(self._tabela, cor=estilo.SERIES["memoria"]))

        topo = QHBoxLayout()
        topo.addWidget(QLabel("Período"))
        topo.addWidget(self._seletor)
        topo.addWidget(self._outro_dia)
        topo.addStretch()

        raiz = QVBoxLayout(self)
        raiz.addLayout(topo)
        raiz.addWidget(self._cabecalho, 0)
        raiz.addWidget(self._cobertura, 0)
        raiz.addWidget(self._tabela, 1)
        raiz.addWidget(self._rodape, 0)

    def _escolher_outro_dia(self, posicao):
        indice = self._outro_dia.itemData(posicao)
        if indice is not None:
            self.trocar_periodo(indice)

    def trocar_periodo(self, indice):
        # Chamado pelo teste E pelo sinal do seletor. Trocar o indice do
        # seletor dispara o sinal, que chama de volta -- entao so' o chamado
        # com o indice ja' certo carrega, e o banco e' lido uma vez so'.
        if self._seletor.currentIndex() != indice:
            self._seletor.setCurrentIndex(indice)
            return
        self._indice = indice
        # A lista "Outro dia" mostra o dia escolhido, ou volta ao convite.
        self._outro_dia.blockSignals(True)
        self._outro_dia.setCurrentIndex(
            self._dias_soltos.index(indice) + 1 if indice in self._dias_soltos else 0)
        self._outro_dia.blockSignals(False)
        self.atualizar()

    def atualizar(self):
        # Os periodos sao recalculados a cada atualizacao: uma aba aberta
        # desde ontem nao pode chamar de "Hoje" o dia de ontem. O seletor foi
        # montado uma vez na construcao com os rotulos daquele instante --
        # numa app 24/7 a virada da meia-noite deixaria um item chamado
        # "14/09" carregando silenciosamente o dia 15/09. Os rotulos sao
        # reescritos aqui, na MESMA lista que fornece o (desde, ate): os dois
        # nunca podem discordar porque vem da mesma chamada de `periodos`.
        # `blockSignals` evita que `setItemText` dispare `currentIndexChanged`
        # e reentre em `trocar_periodo` no meio da atualizacao.
        lista = periodos(self._relogio())
        self._seletor.blockSignals(True)
        try:
            for indice, (rotulo, _desde, _ate) in enumerate(lista):
                self._seletor.setItemText(indice, rotulo)
                if indice in self._dias_soltos:
                    self._outro_dia.setItemText(self._dias_soltos.index(indice) + 1, rotulo)
        finally:
            self._seletor.blockSignals(False)
        _rotulo, desde, ate = lista[self._indice]
        try:
            self._modelo.carregar(desde, ate)
        except Exception as erro:
            self._cabecalho.setText(f"falha ao ler os programas -- {erro}")
            self._cobertura.setText("")
            self._tabela.setRowCount(0)
            self._rodape.setText("")
            return
        self._cabecalho.setText(texto_cabecalho(self._modelo.primeiro_foco))
        self._cobertura.setText(
            texto_cobertura(self._modelo.dias_medidos, self._modelo.dias_do_periodo)
        )
        self._rodape.setText(
            f"{texto_importacao(self._modelo.ultima_importacao)} · "
            f"{texto_atualizado(self._relogio())}"
        )
        linhas = self._modelo.linhas()[:MAXIMO_DE_LINHAS]
        from mypc_monitor.gui.armazenamento_aba import PAPEL_FRACAO, fracoes
        barras = fracoes([linha["uso_s"] for linha in linhas])
        self._tabela.setRowCount(len(linhas))
        for posicao, linha in enumerate(linhas):
            textos = (linha["nome"], texto_uso(linha), texto_cpu(linha), formatar_bytes(linha["rede_bytes"]))
            for coluna, texto in enumerate(textos):
                item = QTableWidgetItem(texto)
                if coluna == 0:
                    item.setData(PAPEL_FRACAO, barras[posicao])
                self._tabela.setItem(posicao, coluna, item)
        self._tabela.resizeColumnsToContents()
        # A coluna do nome leva a barra: larga o bastante para os dois.
        self._tabela.setColumnWidth(0, max(self._tabela.columnWidth(0) * 2, 360))

    def texto_cabecalho(self):
        return self._cabecalho.text()

    def texto_cobertura(self):
        return self._cobertura.text()

    def texto_rodape(self):
        return self._rodape.text()

    def rotulo_do_periodo(self, indice):
        return self._seletor.itemText(indice)

    def celulas(self):
        return [
            [self._tabela.item(linha, coluna).text() for coluna in range(len(COLUNAS))]
            for linha in range(self._tabela.rowCount())
        ]
