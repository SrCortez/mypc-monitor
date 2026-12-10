"""Os processos que mais consomem: CPU, memoria e GPU, em tres colunas.

A aba Ao vivo usa duas linhas por coluna; a aba Historico, tres, com um
cabecalho que diz o trecho e quantas leituras entraram na media.

Lista vazia (comum na GPU, onde os contadores do Windows podem nao existir)
vira um traco, nunca uma linha em branco sem explicacao. Linha em branco so'
no modo `limpar`, quando nao ha medida nenhuma para mostrar.
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from mypc_monitor.gui import estilo
from mypc_monitor.gui.cartao import TRACO, formatar_valor
from mypc_monitor.gui.componentes import LinhaValor

_COLUNAS = (
    ("cpu", "Mais CPU", "%"),
    ("memoria", "Mais memória", "MB"),
    ("gpu", "Mais GPU", "%"),
)
# Ponto colorido no titulo de cada coluna: a cor da peca (paleta unica).
_CORES = {"cpu": estilo.SERIES["cpu"], "memoria": estilo.SERIES["memoria"],
          "gpu": estilo.SERIES["gpu"]}

NAO_MEDIDO = f"{TRACO} não medido"


class PainelProcessos(QWidget):
    def __init__(self, parent=None, linhas=2, rotular_nao_medido=False):
        super().__init__(parent)
        self._rotular_nao_medido = rotular_nao_medido
        self._rotulos = {}
        self._cabecalho = QLabel("")
        self._cabecalho.setObjectName("detalhe")
        self._cabecalho.setHidden(True)
        colunas = QHBoxLayout()
        for chave, titulo, _unidade in _COLUNAS:
            coluna = QWidget()
            coluna.setObjectName("coluna")
            coluna.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            coluna_leiaute = QVBoxLayout(coluna)
            coluna_leiaute.setSpacing(4)
            coluna_leiaute.setContentsMargins(11, 9, 11, 9)
            titulo_coluna = QLabel(
                f'<span style="color:{_CORES[chave]}">■</span>&nbsp; {titulo.upper()}')
            titulo_coluna.setObjectName("cabecalho")
            coluna_leiaute.addWidget(titulo_coluna)
            # Nome a esquerda, valor alinhado a direita (maquete Cockpit).
            rotulos = [LinhaValor(TRACO) for _ in range(linhas)]
            for rotulo in rotulos:
                coluna_leiaute.addWidget(rotulo)
            coluna_leiaute.addStretch()
            self._rotulos[chave] = rotulos
            colunas.addWidget(coluna)
        # Margens PADRAO na raiz, como o `QHBoxLayout(self)` de antes: o
        # layout de colunas aninhado nao tem margem propria, entao a faixa da
        # aba Ao vivo fica com o mesmo recuo. O cabecalho escondido nao ocupa
        # espaco.
        raiz = QVBoxLayout(self)
        raiz.addWidget(self._cabecalho)
        raiz.addLayout(colunas)
        self.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum
        )

    def atualizar(self, processos, cabecalho=None):
        self._mostrar_cabecalho(cabecalho)
        for chave, _titulo, unidade in _COLUNAS:
            # `None` = nao medido; `[]` = medido e ninguem acima de zero. Sem
            # teste de falsy (regra 1).
            itens = processos.get(chave)
            rotulos = self._rotulos[chave]
            if itens is None and self._rotular_nao_medido:
                for indice, rotulo in enumerate(rotulos):
                    rotulo.setText(NAO_MEDIDO if indice == 0 else "")
                continue
            if itens is None:
                itens = []
            for indice, rotulo in enumerate(rotulos):
                rotulo.setText(self._linha(itens, indice, unidade))

    def limpar(self, cabecalho):
        self._mostrar_cabecalho(cabecalho)
        for rotulos in self._rotulos.values():
            for rotulo in rotulos:
                rotulo.setText("")

    def _mostrar_cabecalho(self, cabecalho):
        if cabecalho is None:
            self._cabecalho.setText("")
            self._cabecalho.setHidden(True)
            return
        self._cabecalho.setText(cabecalho)
        self._cabecalho.setHidden(False)

    @staticmethod
    def _linha(itens, indice, unidade):
        if indice >= len(itens):
            return TRACO
        nome, valor = itens[indice]
        return f"{nome}   {formatar_valor(valor, unidade)}"

    def texto(self):
        partes = []
        for chave, _titulo, _unidade in _COLUNAS:
            partes.extend(r.text() for r in self._rotulos[chave])
        return " | ".join(partes)

    def texto_cabecalho(self):
        return self._cabecalho.text()

    def cabecalho_visivel(self):
        return not self._cabecalho.isHidden()
